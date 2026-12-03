from pathlib import Path
from typing import Any, List, Optional, Tuple, TypedDict


class AbacusRunResult(TypedDict):
    """Complete calculation directory, including inputs and OUT.ABACUS."""

    abacus_output_path: Path


class FermiLevelResult(TypedDict):
    fermi_level: float


class BandPlotResult(TypedDict):
    abacus_output_path: Path


class BandGapResult(TypedDict, total=False):
    band_gap: float
    vbm: Optional[float]
    cbm: Optional[float]
    vbm_kpoint_index: Optional[int]
    cbm_kpoint_index: Optional[int]
    vbm_kpoint_value: Optional[Tuple[float, float, float]]
    cbm_kpoint_value: Optional[Tuple[float, float, float]]
    gap_lower: Optional[float]
    gap_upper: Optional[float]
    gap_width: Optional[float]
    gap_center: Optional[float]
    distance_to_fermi: Optional[float]
    fermi_inside_gap: Optional[bool]
    all_gaps: Optional[List[Any]]
    risky: Optional[bool]
    k_target: Optional[int]
    k_target_value: Optional[Tuple[float, float, float]]
