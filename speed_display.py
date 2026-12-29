"""Speed display unit switching. Internal speed remains km/h for alerts and data."""
import math

def display_speed(kmh):
    """Return (number, unit) or (None, None) when no calibrated speed exists."""
    if kmh is None or not math.isfinite(float(kmh)):
        return None, None
    value=max(0.0,float(kmh))
    if value < 1.0:
        return round(value*1000.0, 1), 'm/h'
    return round(value, 2), 'km/h'

def speed_label(kmh):
    value,unit=display_speed(kmh)
    return f'{value:.1f} {unit}' if value is not None and unit=='m/h' else f'{value:.2f} {unit}' if value is not None else 'CALIBRATE'
