"""ASCII DXF の最小パーサ。

グループコードと値の対を読み取り、HEADER 変数と実体（ENTITIES 節および
ユーザー定義ブロック内）を取り出す。バイナリ DXF は対象外であり、
検出した場合は DxfError を送出する。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class DxfError(Exception):
    """DXF として読み取れない場合のエラー。"""


BINARY_SENTINEL = b"AutoCAD Binary DXF"


@dataclass
class Entity:
    """DXF 実体1件。codes は (グループコード, 値文字列) の列である。"""

    type: str
    codes: list[tuple[int, str]] = field(default_factory=list)
    # '' はモデル空間、'BLOCK:<名前>' はブロック定義内を表す。
    context: str = ""
    # POLYLINE の VERTEX 群（それ以外では空）。
    vertices: list["Entity"] = field(default_factory=list)

    def values(self, code: int) -> list[str]:
        return [v for c, v in self.codes if c == code]

    def first(self, code: int, default: str | None = None) -> str | None:
        for c, v in self.codes:
            if c == code:
                return v
        return default

    def layer(self) -> str:
        return (self.first(8, "0") or "0").strip()


@dataclass
class DxfDocument:
    header: dict[str, list[tuple[int, str]]] = field(default_factory=dict)
    entities: list[Entity] = field(default_factory=list)
    encoding: str = "utf-8"

    def header_value(self, name: str, code: int) -> str | None:
        for c, v in self.header.get(name, []):
            if c == code:
                return v
        return None

    @property
    def insunits(self) -> int | None:
        raw = self.header_value("$INSUNITS", 70)
        if raw is None:
            return None
        try:
            return int(float(raw))
        except ValueError:
            return None

    @property
    def acadver(self) -> str | None:
        raw = self.header_value("$ACADVER", 1)
        return raw.strip() if raw else None


def read_bytes(path: str | Path) -> bytes:
    return Path(path).read_bytes()


def decode(data: bytes) -> tuple[str, str]:
    """バイト列を文字列化する。戻り値は (本文, エンコーディング名)。"""
    if data.startswith(BINARY_SENTINEL):
        raise DxfError(
            "バイナリ DXF である。本アプリは ASCII DXF のみを対象とする。"
        )
    if data[:4] == b"AC10" and b"\x00" in data[:64]:
        raise DxfError("DWG 形式の可能性がある。ASCII DXF を指定すること。")
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def parse_pairs(text: str) -> list[tuple[int, str]]:
    """グループコードと値の対の列へ変換する。"""
    lines = text.split("\n")
    # 末尾の空行を除く
    while lines and lines[-1].strip("\r") == "":
        lines.pop()
    if len(lines) % 2 != 0:
        raise DxfError(
            f"行数が奇数（{len(lines)} 行）であり、グループコード対として読めない。"
        )
    pairs: list[tuple[int, str]] = []
    for i in range(0, len(lines), 2):
        code_line = lines[i].strip()
        try:
            code = int(code_line)
        except ValueError:
            raise DxfError(
                f"{i + 1} 行目がグループコードとして読めない: {lines[i]!r}"
            ) from None
        value = lines[i + 1].rstrip("\r")
        pairs.append((code, value))
    return pairs


def _split_entities(
    pairs: list[tuple[int, str]], context: str
) -> list[Entity]:
    """節内の対列を実体ごとに分割する。POLYLINE は VERTEX 群を内包する。"""
    entities: list[Entity] = []
    current: Entity | None = None
    polyline: Entity | None = None  # 収集中の POLYLINE
    for code, value in pairs:
        if code == 0:
            etype = value.strip().upper()
            if etype == "VERTEX" and polyline is not None:
                vertex = Entity("VERTEX", [(0, "VERTEX")], context)
                polyline.vertices.append(vertex)
                current = vertex
                continue
            if etype == "SEQEND" and polyline is not None:
                entities.append(polyline)
                polyline = None
                current = None
                continue
            if polyline is not None:
                # SEQEND 無しで次の実体が始まった場合は打ち切る
                entities.append(polyline)
                polyline = None
            current = Entity(etype, [(0, etype)], context)
            if etype == "POLYLINE":
                polyline = current
            else:
                entities.append(current)
            continue
        if current is not None:
            current.codes.append((code, value))
    if polyline is not None:
        entities.append(polyline)
    return entities


def parse_document(data: bytes) -> DxfDocument:
    text, encoding = decode(data)
    pairs = parse_pairs(text)
    doc = DxfDocument(encoding=encoding)

    section: str | None = None
    buf: list[tuple[int, str]] = []

    def flush(name: str | None, body: list[tuple[int, str]]) -> None:
        if name == "HEADER":
            current_var: str | None = None
            for code, value in body:
                if code == 9:
                    current_var = value.strip()
                    doc.header.setdefault(current_var, [])
                elif current_var is not None:
                    doc.header[current_var].append((code, value))
        elif name == "ENTITIES":
            doc.entities.extend(_split_entities(body, ""))
        elif name == "BLOCKS":
            _parse_blocks(doc, body)
        # TABLES / OBJECTS / CLASSES 等は比較対象外である

    i = 0
    while i < len(pairs):
        code, value = pairs[i]
        if code == 0 and value.strip().upper() == "SECTION":
            if i + 1 < len(pairs) and pairs[i + 1][0] == 2:
                section = pairs[i + 1][1].strip().upper()
                buf = []
                i += 2
                continue
            raise DxfError("SECTION の後に節名（コード2）が無い。")
        if code == 0 and value.strip().upper() == "ENDSEC":
            flush(section, buf)
            section = None
            buf = []
            i += 1
            continue
        if code == 0 and value.strip().upper() == "EOF":
            break
        if section is not None:
            buf.append((code, value))
        i += 1
    if section is not None:
        flush(section, buf)
    return doc


def _parse_blocks(doc: DxfDocument, body: list[tuple[int, str]]) -> None:
    """BLOCKS 節からユーザー定義ブロックの実体を取り出す。

    *Model_Space 等の匿名ブロックは ENTITIES 節と重複するため除外する。
    """
    # BLOCK ... ENDBLK ごとに分割する
    blocks: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] | None = None
    for code, value in body:
        if code == 0 and value.strip().upper() == "BLOCK":
            current = [(code, value)]
            blocks.append(current)
            continue
        if current is not None:
            current.append((code, value))
            if code == 0 and value.strip().upper() == "ENDBLK":
                current = None
    for block in blocks:
        name = ""
        for code, value in block:
            if code == 2:
                name = value.strip()
                break
        if not name or name.startswith("*"):
            continue
        # BLOCK 実体自体（基点など）と内部実体を分ける
        header: list[tuple[int, str]] = []
        inner: list[tuple[int, str]] = []
        started = False
        for code, value in block:
            if code == 0 and value.strip().upper() not in ("BLOCK",):
                started = True
            if not started:
                header.append((code, value))
            elif not (code == 0 and value.strip().upper() == "ENDBLK"):
                inner.append((code, value))
        doc.entities.append(Entity("BLOCK", header, f"BLOCK:{name}"))
        doc.entities.extend(_split_entities(inner, f"BLOCK:{name}"))
