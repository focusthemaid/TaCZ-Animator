"""TaCZ Action presets grouped by the source animation families."""

from .i18n import enum_items

COMMON = """static_idle draw put_away inspect inspect_empty shoot reload_tactical reload_empty
bolt static_bolt_caught run_start run run_hold run_end walk_aiming walk_forward walk_sideway walk_backward"""
EXTENDED = "reload_tactical_xmag reload_empty_xmag inspect_xmag inspect_empty_xmag"
SWITCH = "static_auto static_burst static_semi switch_auto switch_burst switch_semi"
GROUPS = (
    ("COMMON", "Common", ""),
    ("PISTOL", "Pistols and revolvers", EXTENDED + " charge_in charge_out shoot_burst"),
    ("SHOTGUN", "Shotguns", """reload_intro reload_loop reload_loop_2 reload_end reload_intro_empty
        reload_intro_empty_all reload_empty_all reload_empty_easter reload_intro_empty_easter
        reload_empty_intro reload_empty_intro_semi reload_intro_semi reload_loop_semi reload_end_semi
        shoot_last shoot_burst shoot_semi shoot_semi_last inspect_01 inspect_1 inspect_semi inspect_1_semi
        inspect_empty_semi static_idle_semi static_idle_semi_caught switch_semi switch_semi_empty
        switch_pump switch_pump_empty put_away_semi put_away_semi_caught draw_semi draw_semi_caught
        bolt_add_1 bolt_add_2 bolt_add_3 bolt_add_4 bolt_add_5 idle_VG idle_AFG"""),
    ("RIFLE", "Assault rifles", EXTENDED + " " + SWITCH + " handle_on handle_off"),
    ("SMG", "Submachine guns", EXTENDED + " " + SWITCH + " static_AFG static_VG"),
    ("SNIPER", "Rifles", """static_hammer bolt_fast bolt_scope shoot_scope reload_empty_clip
        reload_intro_empty reload_intro reload_loop reload_loop_intro reload_loop_next reload_loop_end
        reload_loop_1_load reload_end reload_end_empty"""),
    ("MG", "Machine guns", """static_ammo_display static_verticle_grip static_angled_foregrip
        shoot_gunparts spin over_heat aim_start aim aim_end"""),
    ("LAUNCHER", "Launchers", "put_down"),
)
CATEGORIES = [(key, title, "") for key, title, _ in GROUPS] + [("JAR", "From JAR", "Names from the selected animation")]
LABELS = {"reload_loop": "reload_loop · 1 round", "reload_loop_2": "reload_loop_2 · 2 rounds"}
PRESETS = {}
for key, _, extra in GROUPS:
    names = (COMMON + " " + extra).split()
    PRESETS[key] = [(name, LABELS.get(name, name), "") for name in names] + [("custom", "Custom name", "")]


def presets(operator, context):
    return enum_items(PRESETS.get(operator.category, PRESETS["COMMON"]))


def reset_preset(operator, context):
    operator.preset = "static_idle"
