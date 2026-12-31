# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
What LinkedIn accepts as a file, and how Plane checks it. The checks read the stored file itself, because a name, a
type and a size that come from the browser say nothing about what was really uploaded.
"""

# Python imports
import mmap
import re
import struct
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from xml.etree import ElementTree

# Third party imports
from botocore.exceptions import BotoCoreError, ClientError

# Module imports
from plane.settings.storage import S3Storage

from .models import PostAttachment
from .services import ReviewError

MB = 1024 * 1024
JPEG, PNG, GIF, MP4, PDF = "image/jpeg", "image/png", "image/gif", "video/mp4", "application/pdf"
DOC, PPT = "application/msword", "application/vnd.ms-powerpoint"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


@dataclass(frozen=True)
class FileRule:
    types: tuple
    max_size: int
    # How many files of this kind one post can have
    max_files: int
    min_size: int = 1


FILE_RULES = {
    # LinkedIn has no limit in megabytes for images. This one keeps the page of a reviewer fast.
    PostAttachment.IMAGES.value: FileRule((JPEG, PNG, GIF), 20 * MB, 20),
    PostAttachment.VIDEO.value: FileRule((MP4,), 500 * MB, 1, min_size=75 * 1024),
    PostAttachment.DOCUMENT.value: FileRule((PDF, DOC, DOCX, PPT, PPTX), 100 * MB, 1),
    # The picture of the card
    PostAttachment.LINK.value: FileRule((JPEG, PNG, GIF), 20 * MB, 1),
}
# LinkedIn takes images below this number of pixels
MAX_PIXELS = 36_152_320
MAX_GIF_FRAMES = 250
MIN_VIDEO_SECONDS, MAX_VIDEO_SECONDS = 3, 30 * 60
MAX_PAGES = 300
# How many pieces of a file are looked at. Real files have far fewer, and every look can be a call to the storage.
_MAX_PIECES = 500


def _problem(code, message):
    return ReviewError(code, message, 400)


def _unreadable():
    return _problem("file_unreadable", "This file is damaged, or it is not the type its name says")


class StoredFile:
    """Random access to a file in the storage, without loading all of it."""

    def __init__(self, asset):
        storage = S3Storage()
        self.client, self.bucket, self.key = storage.s3_client, storage.aws_storage_bucket_name, asset.asset.name
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=self.key)
        except ClientError as error:
            raise _problem("file_missing", "The file did not arrive. Add it again.") from error
        self.size = head["ContentLength"]
        # Changes with every new content, so it shows whether somebody replaced the file afterwards
        self.etag = head["ETag"].strip('"')

    def read(self, start, length):
        if start >= self.size or length <= 0:
            return b""
        end = min(start + length, self.size) - 1
        # The etag makes sure that what is read is what was measured
        response = self.client.get_object(
            Bucket=self.bucket, Key=self.key, Range=f"bytes={start}-{end}", IfMatch=self.etag
        )
        return response["Body"].read()

    def parts(self, part_size=4 * MB):
        for start in range(0, self.size, part_size):
            yield self.read(start, part_size)

    def download(self):
        """A temporary file on disk, because documents can be larger than the memory a request should use."""
        file = tempfile.TemporaryFile()
        for part in self.parts():
            file.write(part)
        file.seek(0)
        return file


def check_file(asset, kind):
    """Return what is known about the file, or raise ReviewError with the reason LinkedIn would not take it."""
    file_type = asset.attributes.get("type")
    check_type(kind, file_type)
    try:
        file = StoredFile(asset)
        check_size(kind, file.size)
        if file_type in (JPEG, PNG, GIF):
            details = _check_image(file, file_type)
        elif file_type == MP4:
            details = _check_video(file)
        else:
            details = _check_document(file, file_type)
    except (BotoCoreError, ClientError) as error:
        raise ReviewError("storage_error", "The file could not be read. Try again.", 502) from error
    return {"etag": file.etag, "size": file.size, **details}


def check_type(kind, file_type):
    if file_type not in FILE_RULES[kind].types:
        raise _problem("wrong_type", "LinkedIn does not accept this type of file here")


def check_size(kind, size):
    rule = FILE_RULES[kind]
    if size > rule.max_size:
        raise _problem("too_large", f"The file is larger than {rule.max_size // MB} MB")
    if size < rule.min_size:
        raise _problem("too_small", "The file is too small")


# Images


def _check_image(file, file_type):
    head = file.read(0, 64 * 1024)
    try:
        if file_type == PNG and head.startswith(b"\x89PNG\r\n\x1a\n"):
            width, height = struct.unpack(">II", head[16:24])
        elif file_type == GIF and head[:6] in (b"GIF87a", b"GIF89a"):
            width, height = struct.unpack("<HH", head[6:10])
            if _gif_frames(b"".join(file.parts())) > MAX_GIF_FRAMES:
                raise _problem("too_many_frames", f"The GIF has more than {MAX_GIF_FRAMES} frames")
        elif file_type == JPEG and head.startswith(b"\xff\xd8"):
            width, height = _jpeg_size(file)
        else:
            raise _unreadable()
    except (struct.error, IndexError) as error:
        raise _unreadable() from error
    if not width or not height:
        raise _unreadable()
    if width * height >= MAX_PIXELS:
        raise _problem("too_many_pixels", f"The image has too many pixels: {width} × {height}")
    return {"width": width, "height": height}


def _jpeg_size(file):
    position = 2
    for _ in range(_MAX_PIECES):
        marker = file.read(position, 9)
        if marker[0] != 0xFF:
            raise _unreadable()
        if marker[1] == 0xFF:
            # Fill byte
            position += 1
            continue
        # The start of the frame has the size: C0 to CF, without the three that mean something else
        if 0xC0 <= marker[1] <= 0xCF and marker[1] not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", marker[5:9])
            return width, height
        position += 2 + struct.unpack(">H", marker[2:4])[0]
    raise _unreadable()


def _gif_frames(data):
    def skip_blocks(position):
        while data[position]:
            position += data[position] + 1
        return position + 1

    def color_table(flags):
        return 3 * 2 ** ((flags & 7) + 1) if flags & 0x80 else 0

    frames, position = 0, 13 + color_table(data[10])
    while position < len(data) and data[position] != 0x3B:
        if data[position] == 0x21:
            position = skip_blocks(position + 2)
        elif data[position] == 0x2C:
            frames += 1
            position = skip_blocks(position + 11 + color_table(data[position + 9]))
        else:
            break
    return frames


# Video


def _boxes(file, start, end):
    """The boxes an MP4 file is made of: their type, and where their content starts and ends."""
    for _ in range(_MAX_PIECES):
        if start + 8 > end:
            return
        header = file.read(start, 16)
        size, name = struct.unpack(">I4s", header[:8])
        content = start + 8
        if size == 1:
            size, content = struct.unpack(">Q", header[8:16])[0], start + 16
        elif size == 0:
            size = end - start
        if size < content - start:
            raise _unreadable()
        yield name, content, min(start + size, end)
        start += size


def _check_video(file):
    try:
        if file.read(4, 4) != b"ftyp":
            raise _unreadable()
        movie = next(((start, end) for name, start, end in _boxes(file, 0, file.size) if name == b"moov"), None)
        header = movie and next((start for name, start, _ in _boxes(file, *movie) if name == b"mvhd"), None)
        if header is None:
            raise _unreadable()
        data = file.read(header, 32)
        # Version 1 has longer dates and a longer duration
        timescale, duration = struct.unpack(">IQ", data[20:32]) if data[0] == 1 else struct.unpack(">II", data[12:20])
    except (struct.error, IndexError) as error:
        raise _unreadable() from error
    if not timescale or not duration:
        raise _problem("no_duration", "The length of this video could not be read. Export it again as MP4.")
    seconds = duration / timescale
    if seconds < MIN_VIDEO_SECONDS:
        raise _problem("video_too_short", f"The video is shorter than {MIN_VIDEO_SECONDS} seconds")
    if seconds > MAX_VIDEO_SECONDS:
        raise _problem("video_too_long", f"The video is longer than {MAX_VIDEO_SECONDS // 60} minutes")
    return {"seconds": round(seconds, 1)}


# Documents


def _check_document(file, file_type):
    head = file.read(0, 1024)
    if file_type in (DOC, PPT):
        # ponytail: the old Office formats do not say how many pages they have in a way worth parsing. LinkedIn
        # checks the limit when the post is published, and its answer is shown then.
        if not head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise _unreadable()
        return {"pages": None}

    with file.download() as content:
        if file_type == PDF:
            if b"%PDF-" not in head:
                raise _unreadable()
            pages = _pdf_pages(content)
        else:
            pages = _office_pages(content, file_type)
    if pages and pages > MAX_PAGES:
        raise _problem("too_many_pages", f"The document has {pages} pages. LinkedIn takes at most {MAX_PAGES}.")
    return {"pages": pages}


_PDF_PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
_PDF_OBJECT_STREAM = re.compile(rb"/Type\s*/ObjStm(?:(?!endobj).){0,2000}?stream\r?\n", re.DOTALL)
# A page list of 300 pages is far smaller. The limit keeps a prepared file from filling the memory.
_MAX_INFLATED = 32 * MB


def _pdf_pages(content):
    """The number of pages, or None when the file does not show it, such as when it is encrypted."""
    with mmap.mmap(content.fileno(), 0, access=mmap.ACCESS_READ) as data:
        pages = sum(1 for _ in _PDF_PAGE.finditer(data))
        inflated = 0
        # Newer files keep their list of pages in compressed streams
        for match in _PDF_OBJECT_STREAM.finditer(data):
            decompress = zlib.decompressobj()
            try:
                text = decompress.decompress(data[match.end() : match.end() + 8 * MB], _MAX_INFLATED - inflated)
            except zlib.error:
                continue
            inflated += len(text)
            pages += sum(1 for _ in _PDF_PAGE.finditer(text))
            if inflated >= _MAX_INFLATED:
                return None
    return pages or None


def _office_pages(content, file_type):
    folder = "word/" if file_type == DOCX else "ppt/"
    try:
        with zipfile.ZipFile(content) as archive:
            names = archive.namelist()
            if "[Content_Types].xml" not in names or not any(name.startswith(folder) for name in names):
                raise _unreadable()
            if file_type == PPTX:
                return sum(1 for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)) or None
            # Word writes the number of pages here. Other programs often leave it out.
            if "docProps/app.xml" not in names or archive.getinfo("docProps/app.xml").file_size > MB:
                return None
            properties = archive.read("docProps/app.xml")
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, zlib.error) as error:
        raise _unreadable() from error
    if b"<!DOCTYPE" in properties:
        # Office never writes one, and expanding what it defines could fill the memory
        return None
    try:
        pages = ElementTree.fromstring(properties).findtext("{*}Pages")
    except ElementTree.ParseError:
        return None
    return int(pages) if pages and pages.isdecimal() else None
