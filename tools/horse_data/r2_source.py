"""Validated game masters and the adapter to the existing workbook generator."""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

FILES = {
    "stallions": "stallion_master.game.json",
    "broodmares": "broodmare_master.game.json",
    "pedigrees": "pedigree_master.json",
    "nodes": "pedigree_master.game.json",
    "abilities": "ability_master.game.json",
}
SLOTS = "t tt ttt tttt ttht tht thtt thht ht htt httt htht hht hhtt hhht".split()
# 馬名の後ろにつく因名（漢字2文字）と年号（数字4桁）。ダビふぁく側と同じ規則。
SUB_NAME_RE = re.compile(r"[0-9]...|[一-龠].")
JST = timezone(timedelta(hours=9))
LOG = logging.getLogger(__name__)


class DatasetVersionMismatch(ValueError):
    """The five masters do not belong to one complete published dataset."""


def publication_cutoff(as_of: str | None = None, now: datetime | None = None) -> datetime:
    # 日付を指定したときは、その日の 11:30 JST（手動で作り直すとき用）。
    # 指定が無いときは実際に動いた時刻。生成は金曜の週次（18:00 JST 起動）だけなので、
    # 11:30 に固定すると金曜 12:00 開始の馬が翌週まで出なくなる。
    if as_of:
        return datetime.combine(date.fromisoformat(as_of), time(11, 30), JST)
    return (now or datetime.now(JST)).astimezone(JST)


def is_published(horse: dict, cutoff: datetime) -> bool:
    value = horse.get("display_start_at")
    if value is None:
        return True
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError("display_start_at must include a timezone")
    return timestamp <= cutoff


def broodmare_dates_available(master: dict) -> bool:
    """牝馬マスターが検証済みの公開開始日時を持つか。

    schema v5 までのマスターは全頭に日時が無い。「制限なし」と区別がつかないので、
    日時を持つマスターだけが付ける field map で見分ける。
    """
    return (master.get("display_start_at_field_map") or {}).get("status") == "verified"


def load_r2(directory: Path) -> dict:
    payloads = {key: json.loads((directory / filename).read_text(encoding="utf-8"))
                for key, filename in FILES.items()}
    versions = {payload.get("dataset_version") for payload in payloads.values()}
    if len(versions) != 1 or not next(iter(versions)):
        raise DatasetVersionMismatch("R2 dataset_version mismatch or missing")
    data = {key: payload[key] for key, payload in payloads.items()}
    data["dataset_version"] = next(iter(versions))
    data["broodmare_dates_available"] = broodmare_dates_available(payloads["broodmares"])
    validate_r2(data)
    return data


def base_horse_name(name: str) -> str:
    """種牡馬の馬名から因名「-霆煉-」や年号「2000」を落とす。血統表はこの形で出る。"""
    match = SUB_NAME_RE.search(name)
    return name.replace(match.group(0), "").replace("-", "") if match else name


def index_rows(rows: list[dict], key: str) -> dict:
    result = {str(row[key]): row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f"Duplicate R2 {key}")
    return result


def validate_r2(data: dict) -> None:
    pedigrees = index_rows(data["pedigrees"], "pedigree_id")
    nodes = index_rows(data["nodes"], "node_id")
    abilities = index_rows(data["abilities"], "game_ability_id")
    for kind, id_field in (("stallions", "game_stallion_id"), ("broodmares", "game_broodmare_id")):
        index_rows(data[kind], id_field)
        for horse in data[kind]:
            node = nodes.get(str(horse["node_id"]))
            if (str(horse["pedigree_id"]) not in pedigrees or node is None
                    or str(node["pedigree_id"]) != str(horse["pedigree_id"])):
                raise ValueError(f"Missing/inconsistent pedigree reference: {horse[id_field]}")
            for field in ("nonordinary_ability_id", "sub_ability_id"):
                ability_id = str(horse.get(field) or "0")
                if ability_id != "0" and ability_id not in abilities:
                    raise ValueError(f"Unknown {field}: {ability_id}")
    for row in [*data["nodes"], *data["pedigrees"]]:
        for factor in row.get("pedigree_effect_ids") or []:
            if type(factor) is not int or not 1 <= factor <= 14:
                raise ValueError(f"Invalid pedigree_effect_ids: {factor}")


def check_population(current: int, previous: int) -> None:
    if current * 100 < previous * 99:
        raise ValueError(f"Published stallions decreased by more than 1%: {previous} -> {current}")


def lines(value: object) -> list[str]:
    values = value if isinstance(value, list) else [value]
    return [line.lstrip() for item in values if item is not None
            for line in str(item).splitlines() if line.strip()]


def skill_card(ability: dict | None, url: str = "") -> dict | None:
    if not ability:
        return None
    details = ability.get("details") or []
    if ability.get("level_max"):
        groups = [("レベル 1", details), ("レベル MAX", ability["level_max"].get("details") or [])]
    elif len(details) >= 2:
        groups = [(f"その{i}", [detail]) for i, detail in enumerate(details, 1)]
    else:
        groups = [("詳細", details)]
    tabs = []
    for label, group in groups:
        tab = {"label": label}
        for field in ("effects", "conditions", "targets", "probability"):
            tab[field] = [line for detail in group for line in lines(detail.get(field))]
        tab["probability"] = ["・" + line.removeprefix("・") for line in tab["probability"]]
        tabs.append(tab)
    return {"name": ability["name"], "description": lines(ability.get("description")),
            "detailUrl": url, "detailTabs": tabs}


def known_ability_urls(abilities: list[dict], metadata: dict) -> dict[str, str]:
    from tools.horse_data.id_ledger import normalize, ability_identity
    catalog = {}
    for horse in metadata.values():
        for field, kind in (("extraordinaryAbility", "nonordinary"), ("innateTalent", "innate")):
            skill = horse.get(field) or {}
            if skill.get("detailUrl"):
                key = (kind, normalize(skill.get("name")), ability_identity(skill.get("description")))
                catalog.setdefault(key, set()).add(skill["detailUrl"])
    urls = {}
    for ability in abilities:
        candidates = catalog.get((ability.get("ability_type"), normalize(ability["name"]),
                                  ability_identity(ability.get("description"))), set())
        if len(candidates) == 1:
            urls[str(ability["game_ability_id"])] = next(iter(candidates))
    return urls


def convert_source(data: dict, ledger: dict, official: dict, metadata: dict,
                   as_of: str | None = None, ability_urls: dict | None = None,
                   previous: list[dict] | None = None) -> tuple[dict, dict]:
    from tools.horse_data import generate_horselist as g
    from tools.horse_data.id_ledger import horse_names, normalize

    pedigrees = index_rows(data["pedigrees"], "pedigree_id")
    nodes = index_rows(data["nodes"], "node_id")
    abilities = index_rows(data["abilities"], "game_ability_id")
    cutoff = publication_cutoff(as_of)
    rows, horse_metadata = [], dict(metadata)
    ability_urls = {**known_ability_urls(data["abilities"], metadata), **(ability_urls or {})}
    previous_serials = {(row["Gender"], row["HorseId"]): row["SerialNumber"] for row in previous or []}
    official_urls = g.build_url_by_serial(official["horse_list"])
    # 祖先名の表記は全書を正とする（ダビふぁくも同じ）。同じ馬でもゲームのマスターと
    # 綴りが違うこと（ビッグゲーム / Big Game）があり、マスターへ寄せると公開中の表示と
    # キーワード検索が変わってしまう。全書に無い馬・祖先だけマスターの名前を使う。
    official_rows = {}
    for row in g.iter_all_rows(official["all"]):
        horse_id = g.compute_horse_id(g.row_value(row, g.COL_SERIAL_NUMBER), row, official_urls)
        official_rows.setdefault((g.row_value(row, g.COL_GENDER), str(horse_id)), row)

    chart_names = {}
    for horse in data["stallions"]:
        chart_names.setdefault(str(horse["pedigree_id"]), base_horse_name(horse["name"]))

    def lineage(pedigree_id: str) -> dict:
        visited = set()
        while pedigree_id in pedigrees and pedigree_id not in visited:
            visited.add(pedigree_id)
            pedigree = pedigrees[pedigree_id]
            if pedigree.get("child_sire_line"):
                return pedigree
            pedigree_id = str(pedigree.get("father_pedigree_id"))
        return {}

    for gender, kind, id_field in (("0", "stallions", "game_stallion_id"), ("1", "broodmares", "game_broodmare_id")):
        horses = data[kind]
        if kind == "broodmares" and not data["broodmare_dates_available"]:
            # 日時が無いと公開前の馬を見分けられないので、全書に載っている牝馬だけを出す。
            # 台帳で全書と結び付いていない馬は、下で全書の行から補う。
            horses = [horse for horse in horses if any(
                (gender, str(horse_id)) in official_rows
                for entry in [ledger[kind][str(horse[id_field])]]
                for horse_id in [entry["HorseId"], *entry.get("legacy_ids", [])])]
            LOG.warning("Broodmare start dates unavailable: %d of %d kept (official only)",
                        len(horses), len(data[kind]))
        names = {name for horse in horses for name in horse_names(horse, nodes)}
        for horse in sorted(horses, key=lambda h: int(ledger[kind][str(h[id_field])]["SerialNumber"])):
            if not is_published(horse, cutoff):
                continue
            identity = ledger[kind][str(horse[id_field])]
            row = [""] * 112

            def put(column: int, value: object) -> None:
                row[column - 1] = value

            put(g.COL_GENDER, gender)
            put(g.COL_SERIAL_NUMBER, identity["SerialNumber"])
            put(g.COL_HORSE_ID, identity["HorseId"])
            put(g.COL_HORSE_NAME, horse["name"])
            pedigree = pedigrees[str(horse["pedigree_id"])]
            node = nodes[str(horse["node_id"])]
            put(g.COL_PARENT_LINE, (lineage(str(horse["pedigree_id"])).get("child_sire_line") or {}).get("name", ""))
            factors = node.get("pedigree_effect_ids") or pedigree.get("pedigree_effect_ids") or []
            for i, factor in enumerate(factors[:3]):
                put(g.COL_FACTOR_NAME_1 + i, f"{factor:02}")
            if gender == "0":
                put(g.COL_RARE, horse["rarity"])
                put(g.COL_ICON, (horse.get("header_badge") or {}).get("asset_key") or "")
                put(g.COL_TALENT_SLOTS, horse["talent_slot_count"])
                distance = horse.get("distance") or {}
                put(g.COL_DISTANCE_MIN, f'{distance.get("min", "")}〜{distance.get("max", "")}')
                put(g.COL_GROWTH, horse.get("growth"))
                put(g.COL_RUNNING_STYLE, horse.get("running_style"))
                put(g.COL_DIRT, {"△": 1, "〇": 2, "○": 2, "◎": 3}.get(horse.get("dirt"), ""))
                for column, field in ((g.COL_HEALTH, "health"), (g.COL_CLEMENCY, "temperament"),
                                      (g.COL_ACHIEVEMENT, "achievement"), (g.COL_POTENTIAL, "potential"), (g.COL_STABLE, "stability")):
                    put(column, {"A": 1, "B": 2, "C": 3}.get(horse.get(field), ""))
            else:
                grade = horse["broodmare_grade"]
                if not grade["exchange_ticket_eligible"]:
                    put(g.COL_RARE, 1)
                    put(g.COL_ICON, f'list_icn_cat_sale_{dict(X="05", W="06", V="07", U="08", Y="09")[grade["code"]]}.png')
            official_row = official_rows.get((gender, str(identity["HorseId"])))
            ancestor_aliases: dict[str, str] = {}
            for slot, path in enumerate(SLOTS):
                ancestor_id = str(horse["pedigree_id"])
                for step in path:
                    ancestor_id = str(pedigrees.get(ancestor_id, {}).get("father_pedigree_id" if step == "t" else "mother_pedigree_id"))
                ancestor = pedigrees.get(ancestor_id)
                if ancestor is None:
                    LOG.warning("Missing ancestor: %s %s", identity["HorseId"], path)
                    continue
                line = lineage(ancestor_id)
                # 血統表の祖先名はゲームの表記に合わせる。種牡馬として買える馬は
                # 血統表にもその馬名（因名・年号を除く）で出るので最優先にする。
                # 載っていない馬は全書の表記、それも無ければマスターの名前。
                official_name = g.row_value(official_row, g.COL_NAME_T + slot) if official_row else ""
                name = (chart_names.get(ancestor_id) or official_name
                        or ancestor.get("pedigree_name") or ancestor.get("canonical_name", ""))
                if official_name and official_name != name:
                    ancestor_aliases[name] = official_name
                put(g.COL_NAME_T + slot, name)
                put(g.COL_PARENT_LINE_T + slot, (line.get("parent_sire_line") or {}).get("name", ""))
                put(g.COL_SON_T + slot, (line.get("child_sire_line") or {}).get("name", ""))
                # 祖先の因子は pedigree 行から取る。無印版が無く年号版（-01）が基本扱いの馬
                # （ネヴァービートなど）は -00 ノードを持たないので、ノードだけ見ると因子が落ちる。
                ancestor_factors = (ancestor.get("pedigree_effect_ids")
                                    or nodes.get(ancestor_id + "-00", {}).get("pedigree_effect_ids") or [])
                for i, factor in enumerate(ancestor_factors[:3]):
                    put(g.COL_FACTOR_T1 + slot * 3 + i, f"{factor:02}")
            ability_id = str(horse.get("nonordinary_ability_id") or "0")
            ability = abilities.get(ability_id)
            innate_id = str(horse.get("sub_ability_id") or "0")
            innate = abilities.get(innate_id)
            if innate and innate.get("ability_type") != "innate":
                raise ValueError(f"sub_ability_id is not innate: {innate_id}")
            put(g.COL_ABILITY, ability["name"] if ability else "")
            horse_metadata[g.horse_metadata_key(gender, identity["HorseId"])] = {
                "extraordinaryAbility": skill_card(ability, ability_urls.get(ability_id, "")),
                "innateTalent": skill_card(innate, ability_urls.get(innate_id, "")),
                "abilityGameId": ability_id if ability else None,
                "sourceGameId": str(horse[id_field]),
                "legacy_ids": identity.get("legacy_ids", []),
            }
            if ancestor_aliases:
                metadata_key = g.horse_metadata_key(gender, identity["HorseId"])
                horse_metadata[metadata_key]["ancestorAliases"] = ancestor_aliases
            rows.append(row)
        used_serials = {int(entry["SerialNumber"]) for entry in ledger[kind].values()}
        next_serial = max([0, *used_serials, *[int(serial) for (sex, _), serial in previous_serials.items() if sex == gender]])
        for row in g.iter_all_rows(official["all"]):
            if g.row_value(row, g.COL_GENDER) == gender and normalize(g.row_value(row, g.COL_HORSE_NAME)) not in names:
                row = list(row)
                horse_id = g.compute_horse_id(g.row_value(row, g.COL_SERIAL_NUMBER), row, official_urls)
                serial = previous_serials.get((gender, horse_id), g.row_value(row, g.COL_SERIAL_NUMBER))
                if int(serial) in used_serials:
                    next_serial += 1
                    serial = f"{next_serial:05}"
                used_serials.add(int(serial))
                next_serial = max(next_serial, int(serial))
                row[g.COL_HORSE_ID], row[g.COL_SERIAL_NUMBER] = horse_id, serial
                rows.append(row[1:])
    return {"all": rows, "horse_list": official["horse_list"]}, horse_metadata
