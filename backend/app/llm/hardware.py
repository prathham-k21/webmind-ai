"""Hardware detection utilities for CPU/CUDA inference and embedding selection."""

import os

from pydantic import BaseModel


class HardwareProfile(BaseModel):
    """Detected compute capabilities with safe CPU fallback."""

    cpu_count: int
    torch_installed: bool
    cuda_available: bool
    cuda_device_count: int
    recommended_device: str


def detect_hardware() -> HardwareProfile:
    """Inspect local CPU/CUDA availability without assuming GPU presence."""
    cpu_count = os.cpu_count() or 1
    try:
        import torch  # type: ignore[import-not-found]

        cuda_available = bool(torch.cuda.is_available())
        cuda_device_count = int(torch.cuda.device_count()) if cuda_available else 0
        return HardwareProfile(
            cpu_count=cpu_count,
            torch_installed=True,
            cuda_available=cuda_available,
            cuda_device_count=cuda_device_count,
            recommended_device="cuda" if cuda_available else "cpu",
        )
    except ImportError:
        return HardwareProfile(
            cpu_count=cpu_count,
            torch_installed=False,
            cuda_available=False,
            cuda_device_count=0,
            recommended_device="cpu",
        )
