from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

HOST = "127.0.0.1"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    root: Path
    port: int
    proto_port: int
    token: str
    dev_origin: str | None = None
    max_upload: int = MAX_UPLOAD_BYTES
    web_dist: Path = field(default_factory=lambda: Path(__file__).resolve().parents[1] / "web" / "dist")

    @property
    def hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    @property
    def origins(self) -> set[str]:
        allowed = {f"http://{h}" for h in self.hosts}
        if self.dev_origin:
            allowed.add(self.dev_origin.rstrip("/"))
        return allowed

    @property
    def proto_origins(self) -> list[str]:
        return [f"http://127.0.0.1:{self.proto_port}", f"http://localhost:{self.proto_port}"]

    @property
    def prototype_dir(self) -> Path:
        return self.root / "docs" / "04-ux" / "prototype"
