/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// plane imports
import { InputField } from "@makeplane/propel/components/input-field";
import { cn } from "@plane/utils";

type Props = {
  disabled: boolean;
  error?: string;
  /** What screen readers call each field. The visible labels are short. */
  getFieldName: (label: string) => string;
  hint: string;
  labels: string[];
  legend: string;
  name: string;
  onChange: (index: number, text: string) => void;
  /** As typed, because a number that is being changed can be empty for a moment. */
  values: string[];
};

/** A row of whole numbers: the points for each level of something. */
export function PointsFields(props: Props) {
  const { disabled, error, getFieldName, hint, labels, legend, name, onChange, values } = props;
  const hintId = `${name}-hint`;

  return (
    <fieldset className="space-y-2" aria-describedby={hintId} disabled={disabled}>
      <legend className="text-body-xs-medium text-primary">{legend}</legend>
      <div
        className={cn("grid gap-2", labels.length > 6 ? "grid-cols-5 sm:grid-cols-10" : "grid-cols-3 sm:grid-cols-6")}
      >
        {labels.map((label, index) => (
          <InputField
            key={label}
            size="lg"
            orientation="vertical"
            name={`${name}_${index}`}
            label={label}
            aria-label={getFieldName(label)}
            inputMode="numeric"
            maxLength={4}
            value={values[index]}
            onChange={(e) => onChange(index, e.target.value.trim())}
            disabled={disabled}
          />
        ))}
      </div>
      <p
        id={hintId}
        role={error ? "alert" : undefined}
        className={cn("text-caption-md-regular", error ? "text-danger-primary" : "text-tertiary")}
      >
        {error ?? hint}
      </p>
    </fieldset>
  );
}
