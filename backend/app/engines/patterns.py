"""Regex tables from the original app. Patterns are JavaScript regex sources compiled through `jsutil.rx`."""
from __future__ import annotations

from collections.abc import Callable

from .jsutil import test

# Manual detection per OEH strategy: `subj` finds sentences about the strategy, `pos` confirms it is optimised.
# Optional `neg` rejects incidental subject hits that are not about that strategy's control action (Fix 5).
FEAT: dict[int, dict[str, str]] = {
    1: {"subj": r"optimum start|optimal start|start\s*\/\s*stop|schedule start|start at", "pos": r"optimum|optimal|adaptive"},
    2: {"subj": r"(space|zone|room) temp\w*[^.]{0,20}set\s*-?point|set\s*-?point[^.]{0,20}°\s*C\s*cooling",
        "pos": r"setback|adaptive|\b2[1-3]\s*(?:–|-|to)\s*2[4-6]\b|resched\w*|reset[^.]{0,30}(outside|outdoor)|based on the (outside|outdoor)( air)? temp"},
    3: {"subj": r"supply air temp|\bSAT\b|(?:cooling|heating) coil air off temp", "pos": r"reset|trim|load.based|reschedul",
        "neg": r"supply air (?:alarm|fault|sensor (?:fail|fault))|alarm label"},
    4: {"subj": r"chiller[^.]{0,40}(stag|sequenc|lead|lag|rotation)|(stag|sequenc|lead|lag)[^.]{0,40}chiller",
        "pos": r"load.based|demand.based|optimi[sz]|kW\/kWr|efficiency.based|(return|leaving) (water )?temp\w*|low.load|stage (up|down)"},
    5: {"subj": r"(duct |supply )?static pressure", "pos": r"reset|trim",
        "neg": r"static pressure control|constant (duct )?pressure|sensor is (?:fitted|displayed)|graphic"},
    6: {"subj": r"hot water[^.]{0,20}temp|heating water|HHW|boiler[^.]{0,40}(temp|set\s*-?point|reset)",
        "pos": r"reset|outdoor.compensat|weather.compensat",
        "neg": r"monitor the performance|override certain|boiler system and override"},
    7: {"subj": r"chilled water[^.]{0,25}(temp|set\s*-?point)|CHWST", "pos": r"reset|optimi[sz]"},
    8: {"subj": r"condenser water[^.]{0,40}(temp|set\s*-?point)|cooling tower[^.]{0,40}(temp|set\s*-?point|approach|reset)",
        "pos": r"reset|wet.?bulb|approach|optimi[sz]",
        "neg": r"pump enable|tower pump|enable(?:d|s)? when the chiller"},
    9: {"subj": r"expansion valve|\bEEV\b", "pos": r"electronic"},
    10: {"subj": r"economi[sz]er|economy cycle|free cooling", "pos": r"economi[sz]|economy cycle|free cooling"},
    11: {"subj": r"night purge|night flush|pre-?cool", "pos": r"night purge|night flush|pre-?cool"},
    12: {"subj": r"CO2|CO₂|demand.controlled|outside air|outdoor air",
         "pos": r"demand.controlled|\bDCV\b|modulat\w*[^.]{0,20}(outside|outdoor) air|based on CO2|modulat\w*[^.]{0,40}CO2\s*set\s*-?point|CO2 control"},
    13: {"subj": r"car\s?park|\bCO (monitoring )?system", "pos": r"(based on|controlled by|modulat\w*)[^.]{0,30}\bCO\b|\bCO\b[^.]{0,20}(control|demand)|\bCO monitoring system|enable the CO system"},
    14: {"subj": r"secondary[^.]{0,40}(chw|chilled).{0,40}(pump|dP|differential)|differential pressure[^.]{0,40}(reset|set\s*-?point|secondary)",
         "pos": r"reset|trim",
         "neg": r"sensor is fitted|alarm|displayed on"},
    15: {"subj": r"air.cooled|head pressure", "pos": r"float|variable head|reset"},
    16: {"subj": r"head pressure|condenser water[^.]{0,40}(temp|set\s*-?point|float)|cooling tower[^.]{0,40}(temp|approach|wet.?bulb)",
         "pos": r"float|variable head|wet.?bulb",
         "neg": r"pump enable|tower pump|enable(?:d|s)? when the chiller"},
    17: {"subj": r"energy (management|target|plan|review)|NABERS|star rating|\bKPI", "pos": r"target|plan|KPI|NABERS|star rating"},
    18: {"subj": r"training|awareness|induction", "pos": r"training|awareness|induction"},
    19: {"subj": r"predictive maintenance|condition.based maintenance|fault detection|\bFDD\b|(?<!out of )maintenance(?!\s+flag)",
         "pos": r"predictive|condition.based|fault detection|\bFDD\b",
         "neg": r"out of service|service flag|maintenance flag"},
    20: {"subj": r"software|program|firmware|backup|version", "pos": r"backup|version control|audit|change log"},
}

# OEH strategy -> G36 §5 sections and the clause filter (`re` on the clause title, or `ty` on its type, case-sensitive).
G36X: dict[int, dict] = {
    1: {"sec": ["5.4", "5.15"], "re": r"warm.?up|cool.?down|optimal|setback|setup|occupied|unoccupied|mode"},
    2: {"sec": ["5.3"], "re": r"."},
    3: {"sec": ["5.16", "5.18"], "re": r"supply air temp|\bSAT\b|trim|cooling coil|heating coil"},
    4: {"sec": ["5.20"], "re": r"stag|enable|lead|lag|sequenc|chiller"},
    5: {"sec": ["5.16"], "re": r"static pressure|supply fan"},
    6: {"sec": ["5.21"], "re": r"reset|set.?point|HWST|boiler|stag"},
    7: {"sec": ["5.20"], "re": r"chilled water supply|CHWST|plant reset|reset"},
    8: {"sec": ["5.20"], "re": r"condenser|tower|head pressure"},
    10: {"sec": ["5.16", "5.18"], "re": r"economi[sz]|high.?limit|outdoor air damper|return air damper|relief|return fan"},
    12: {"sec": ["5.2", "5.16", "5.18"], "re": r"outdoor air|ventilation|minimum|CO2|occupancy"},
    14: {"sec": ["5.20"], "re": r"pump|differential pressure|\bDP\b"},
    16: {"sec": ["5.20"], "re": r"condenser water pump|tower|head pressure"},
    19: {"sec": ["5.16", "5.18", "5.20", "5.21", "5.22"], "ty": r"AFDD|Alarm|Performance Monitoring"},
}

# Equipment types switched on from the building manual.
G36EQ_RULES: dict[str, Callable[[str], bool]] = {
    "VAV-CO": lambda t: test(r"\bVAV\b", t) and not test(r"reheat", t),
    "VAV-RH": lambda t: test(r"\bVAV\b", t) and test(r"reheat", t),
    "FPTU": lambda t: test(r"fan.?powered|series fan|parallel fan|\bFPTU\b|\bFPB\b", t),
    "DD-IN": lambda t: test(r"dual.?duct", t),
    "DD-DIS": lambda t: test(r"dual.?duct", t),
    "AHU-MZ": lambda t: test(r"\bAHUs?\b|air.handling", t) and test(r"\bVAV\b|multi(ple)?.?zone", t),
    "AHU-DFDD": lambda t: test(r"dual.?fan dual.?duct", t),
    "AHU-SZ": lambda t: test(r"single.?zone", t),
    "EF": lambda t: test(r"exhaust fan", t),
    "CHW": lambda t: test(r"chiller|chilled water", t),
    "HW": lambda t: test(r"boiler|heating hot water|hot water plant|\bHHW\b", t) and not test(r"no heating", t),
    "FCU": lambda t: test(r"fan.?coil|\bFCUs?\b", t),
}

# Zone "if applicable" points switched on when the manual mentions the option.
G36ZONE_A: dict[str, str] = {
    "ZN-WIN": r"window",
    "ZN-OCC": r"occupancy sensor|occupancy detect|motion sensor|\bPIR\b",
    "ZN-OVR": r"override|after.?hours? (button|request|switch)",
    "ZN-TSP-ADJ": r"set.?point adjust|adjustable set.?point|local adjust",
    "ZN-CO2": r"CO2|CO₂",
}


def g36_cond_ok(c: str, t: str) -> bool:
    """Whether a G36 §4 point condition holds for the building described by manual text `t`."""
    wse = test(r"water.?side economi|\bWSE\b|plate heat exchanger", t)
    ps = test(r"primary.?secondary|secondary (chw|chilled|pump|loop)", t)
    po = test(r"primary.?only|variable primary", t) and not ps
    rules: list[tuple[str, Callable[[], bool]]] = [
        (r"^optional", lambda: False),
        (r"relief dampers but no relief fan", lambda: test(r"relief damper", t) and not test(r"relief fan", t)),
        (r"return fan", lambda: test(r"return fan", t)),
        (r"relief fan", lambda: test(r"relief fan", t)),
        (r"water.?cooled", lambda: test(r"water.?cooled|cooling tower", t)),
        (r"no WSE", lambda: po and not wse),
        (r"without WSE", lambda: ps and not wse),
        (r"WSE", lambda: wse),
        (r"primary.?only", lambda: po),
        (r"secondary loop", lambda: ps),
        (r"freezing", lambda: test(r"freez|snow|sub.?zero|below (0|zero)", t)),
        (r"min OA damper", lambda: test(r"minimum (outside|outdoor) air damper|min(imum)?\.? OA damper", t)),
        (r"AFMS", lambda: test(r"airflow measur|AFMS|airflow station", t)),
        (r"exhaust fans controlled by temperature", lambda: test(r"exhaust fan[^.]{0,60}temperature", t)),
        (r"head pressure", lambda: test(r"head pressure", t)),
        (r"variable speed (chw|hw) pumps",
         lambda: test(r"pump[^.]{0,40}(VSD|VFD|variable speed)|(VSD|VFD|variable speed)[^.]{0,40}pump", t)),
        (r"isolation valves", lambda: test(r"isolation valve", t)),
        (r"FCUs with a cooling coil", lambda: not test(r"heating only", t)),
        (r"FCUs with a heating coil", lambda: test(r"heating|reheat|hot water", t) and not test(r"no heating", t)),
    ]
    for pat, f in rules:
        if test(pat, c):
            return f()
    return True
