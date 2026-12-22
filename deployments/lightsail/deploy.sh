#!/bin/bash
# Runs one build of Plane on the Lightsail server. .github/workflows/deploy-lightsail.yml sends it there and
# starts it as root, with the ECR password on stdin:  deploy.sh <registry>/<namespace> <git sha>
#
# It finds the running Plane through Docker Compose's labels and keeps that installation: the same folder,
# plane.env, project name and volumes. The output ends up in a public GitHub log, so it never prints settings
# or application logs.
set -euo pipefail
umask 077

IMAGES="$1"
TAG="$2"
REGISTRY="${IMAGES%%/*}"

stop() {
  echo "$1" >&2
  exit 1
}

trap 'docker logout "$REGISTRY" >/dev/null 2>&1 || true' EXIT
docker login -u AWS --password-stdin "$REGISTRY" >/dev/null 2>&1 || stop "Could not sign in to ECR. Nothing was changed."
exec </dev/null

docker compose up --help | grep -e --wait-timeout >/dev/null ||
  stop "Docker Compose on the server is too old: it has no 'up --wait-timeout'. Nothing was changed."

# --- Find the running installation
mapfile -t found < <(docker ps -q --filter label=com.docker.compose.service=beat-worker)
[ "${#found[@]}" -eq 1 ] ||
  stop "Expected one running Plane (its beat-worker container) but found ${#found[@]}. Nothing was changed."
label() { docker inspect -f "{{index .Config.Labels \"com.docker.compose.$1\"}}" "${found[0]}"; }

dir=$(label project.working_dir)
env_file=$(label project.environment_file)
[ -n "$env_file" ] || env_file="$dir/plane.env"
previous=$(sed -n 's/^APP_RELEASE=//p' "$env_file" | tail -n 1)
[ -n "$previous" ] || stop "No APP_RELEASE in $env_file. Nothing was changed."

compose=(docker compose --project-name "$(label project)" --project-directory "$dir" --env-file "$env_file")
IFS=, read -ra files <<<"$(label project.config_files)"
for file in "${files[@]}"; do compose+=(-f "$file"); done

export APP_RELEASE="$TAG" # wins over the value in plane.env, which changes only once the new version works
"${compose[@]}" config --images | grep -xF "$IMAGES/plane-backend:$TAG" >/dev/null ||
  stop "The server's compose file does not use $IMAGES: check DOCKERHUB_USER in $env_file. Nothing was changed."
mapfile -t services < <("${compose[@]}" config --services | grep -xE 'web|space|admin|live|api|worker|beat-worker|proxy')

# --- Download first, so a failed download changes nothing
echo "Downloading $TAG"
"${compose[@]}" pull --quiet "${services[@]}"

# --- Back up the database, then migrate it
if "${compose[@]}" ps --services --status running | grep -x plane-db >/dev/null; then
  backups="$dir/deploy-backups"
  mkdir -p "$backups"
  "${compose[@]}" exec -T plane-db sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' >"$backups/unfinished"
  mv "$backups/unfinished" "$backups/$(date -u +%Y%m%d-%H%M%S)-before-$TAG.dump"
  find "$backups" -name '*.dump' | sort -r | tail -n +6 | xargs -r -d '\n' rm --
  echo "Database backed up"
else
  echo "The database is not in this compose project, so it was not backed up"
fi
"${compose[@]}" run --rm --no-deps -T migrator

# --- Switch over, or go back
# The API answering says nothing about a worker or live server that keeps crashing, so every container must also
# stay up, without a restart, for 30 seconds.
steady() {
  local ids before after
  mapfile -t ids < <("${compose[@]}" ps -q "${services[@]}")
  before=$(docker inspect -f '{{.Name}} {{.State.Status}}, restarts: {{.RestartCount}}' "${ids[@]}") || return 1
  sleep 30
  after=$(docker inspect -f '{{.Name}} {{.State.Status}}, restarts: {{.RestartCount}}' "${ids[@]}") || return 1
  if [ "$before" != "$after" ] || grep -v ' running,' <<<"$after" >/dev/null; then
    printf 'A container keeps stopping:\n%s\n' "$after" >&2
    return 1
  fi
}

# Only Plane's own services are started, so the database, queue and file storage are left alone.
start() {
  export APP_RELEASE="$1"
  "${compose[@]}" up -d --no-deps --wait --wait-timeout 600 "${services[@]}" || return 1
  for _ in $(seq 60); do
    if "${compose[@]}" exec -T api wget -q -O /dev/null http://127.0.0.1:8000/api/instances/ 2>/dev/null; then
      steady
      return
    fi
    sleep 5
  done
  return 1
}

if ! start "$TAG"; then
  echo "$TAG did not come up, going back to $previous" >&2
  start "$previous" || stop "$previous did not come up either. Look at the server: the site may be down."
  stop "Back on $previous. The database keeps the new migrations; the backup from before them is in $dir/deploy-backups."
fi
sed -i "s|^APP_RELEASE=.*|APP_RELEASE=$TAG|" "$env_file"

# --- Remove older builds, keeping this one and the one before it
docker images --format '{{.Repository}}:{{.Tag}}' | { grep -F "$IMAGES/plane-" || true; } |
  { grep -vE ":($TAG|$previous)\$" || true; } | xargs -r docker rmi >/dev/null || true
echo "Deployed $TAG"
