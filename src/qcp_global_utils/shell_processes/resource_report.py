"""Serializable measurements for a sampled process tree."""

from pydantic import BaseModel, ConfigDict, NonNegativeFloat, NonNegativeInt


class Measurements(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class CpuComponents(Measurements):
    user: NonNegativeFloat
    system: NonNegativeFloat
    total: NonNegativeFloat


class CpuClasses(Measurements):
    idle: CpuComponents
    serial: CpuComponents
    parallel: CpuComponents


class TimeRatios(Measurements):
    idle: NonNegativeFloat
    serial: NonNegativeFloat
    parallel: NonNegativeFloat


class PeakLoads(Measurements):
    cpu_user: NonNegativeFloat
    cpu_system: NonNegativeFloat
    cpu_total: NonNegativeFloat


class ProcessResourceUsage(Measurements):
    """CPU loads are percentages of one core, times are seconds and memory aliases are GiB."""

    wall_seconds: NonNegativeFloat
    cpu_seconds: NonNegativeFloat
    average_cpu_percent: NonNegativeFloat
    peak_cpu_percent: NonNegativeFloat
    average_rss_bytes: NonNegativeFloat
    peak_rss_bytes: NonNegativeInt
    samples: NonNegativeInt

    # Per-class time and load distinguish elapsed time from user and system CPU time.
    times: CpuClasses
    time_ratios: TimeRatios
    avr_loads: CpuClasses
    max_loads: PeakLoads
    real_time: NonNegativeFloat
    clocked_time: NonNegativeFloat
    peak_memory: NonNegativeFloat
    avr_memory: NonNegativeFloat
