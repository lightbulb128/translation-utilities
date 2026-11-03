from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class Crop(BaseModel):
    x: int
    y: int
    w: int
    h: int


class PageTransform(BaseModel):
    angle: float = 0.0
    crop: Crop
    scaleX: float = 1.0
    scaleY: float = 1.0
    status: Literal["raw", "generated", "adjusted", "reviewed"] = "raw"
    warning: Optional[str] = None


class PageInfo(BaseModel):
    id: str
    name: str
    width: int
    height: int
    dpi: Optional[float] = None
    mode: str = "L"
    transform: PageTransform


class Settings(BaseModel):
    scanDir: str = "scan"
    outDir: str = "cut"


class WorkspaceInfo(BaseModel):
    root: str
    scanDir: str
    outDir: str
    pages: list[PageInfo]
    settings: Settings


class SizeSpec(BaseModel):
    w: int = Field(gt=0)
    h: int = Field(gt=0)


class GenerateRequest(BaseModel):
    scope: Literal["all", "page"] = "all"
    pageIds: list[str] = Field(default_factory=list)
    sizePolicy: Literal["individual", "interior", "uniform"] = "individual"
    sizeMode: Literal["any", "previous", "next", "custom"] = "any"
    customSize: Optional[SizeSpec] = None


class ExportRequest(BaseModel):
    pageIds: list[str] = Field(default_factory=list)
    overwrite: bool = False


class UpdatePagesRequest(BaseModel):
    pages: dict[str, PageTransform]


class OpenRequest(BaseModel):
    path: str
