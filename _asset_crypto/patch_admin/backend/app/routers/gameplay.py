"""Server-authoritative starter monster collection, gacha summon, level-up & turn-based battle API."""

from __future__ import annotations

import secrets
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import PlayerAccount, PlayerMonster
from ..security import get_current_player

router = APIRouter(prefix="/api/game", tags=["gameplay"])

# 12 original monster species (5 elements, 4 rarity tiers)
SPECIES_CATALOG: List[dict] = [
    # Starters (R)
    {"id": "ignis_cub",   "name": "Hỏa Miêu",       "element": "fire",     "rarity": "R",   "hp": 115, "atk": 26, "def": 16, "spd": 22, "skill": "Móng Vuốt Lửa",     "starter": True,  "color": "#f97316"},
    {"id": "aqua_fin",    "name": "Thủy Long Bé",   "element": "water",    "rarity": "R",   "hp": 128, "atk": 22, "def": 20, "spd": 19, "skill": "Sóng Xung Kích",    "starter": True,  "color": "#38bdf8"},
    {"id": "leaf_sprout", "name": "Mầm Diệp Linh",  "element": "grass",    "rarity": "R",   "hp": 124, "atk": 23, "def": 19, "spd": 20, "skill": "Bão Lá Xanh",       "starter": True,  "color": "#22c55e"},
    # R
    {"id": "spark_kit",   "name": "Lôi Cáo Nhỏ",    "element": "electric", "rarity": "R",   "hp": 108, "atk": 27, "def": 14, "spd": 28, "skill": "Tia Chớp Nhanh",    "starter": False, "color": "#facc15"},
    {"id": "glow_moth",   "name": "Quang Điệp",     "element": "light",    "rarity": "R",   "hp": 118, "atk": 24, "def": 17, "spd": 23, "skill": "Bụi Sao Sáng",      "starter": False, "color": "#e879f9"},
    # SR
    {"id": "pyro_wolf",   "name": "Xích Lang",      "element": "fire",     "rarity": "SR",  "hp": 152, "atk": 37, "def": 23, "spd": 30, "skill": "Nanh Dung Nham",    "starter": False, "color": "#ea580c"},
    {"id": "coral_drake", "name": "San Hô Long",    "element": "water",    "rarity": "SR",  "hp": 168, "atk": 32, "def": 29, "spd": 24, "skill": "Thủy Long Cuộn",    "starter": False, "color": "#0284c7"},
    {"id": "thorn_stag",  "name": "Lộc Gai Cổ",     "element": "grass",    "rarity": "SR",  "hp": 162, "atk": 34, "def": 27, "spd": 26, "skill": "Rừng Rậm Trói",     "starter": False, "color": "#16a34a"},
    {"id": "volt_falcon", "name": "Điện Ưng",       "element": "electric", "rarity": "SR",  "hp": 144, "atk": 39, "def": 21, "spd": 38, "skill": "Sấm Sét Bổ Nhào",   "starter": False, "color": "#eab308"},
    # SSR
    {"id": "solar_griff", "name": "Thái Dương Sư",  "element": "light",    "rarity": "SSR", "hp": 215, "atk": 48, "def": 34, "spd": 36, "skill": "Nhật Thực Thánh",   "starter": False, "color": "#c084fc"},
    {"id": "abyss_whale", "name": "Hải Vương Kình", "element": "water",    "rarity": "SSR", "hp": 240, "atk": 44, "def": 38, "spd": 28, "skill": "Đại Hồng Thủy",     "starter": False, "color": "#0ea5e9"},
    # UR
    {"id": "aether_phx",  "name": "Phượng Hoàng Ánh Sáng", "element": "fire", "rarity": "UR", "hp": 275, "atk": 62, "def": 42, "spd": 45, "skill": "Thiên Hỏa Niết Bàn", "starter": False, "color": "#fb7185"},
]

SPECIES_BY_ID: Dict[str, dict] = {s["id"]: s for s in SPECIES_CATALOG}

_ADVANTAGE: Dict[str, str] = {
    "fire": "grass",
    "grass": "water",
    "water": "fire",
    "electric": "water",
    "light": "electric",
}

SUMMON_COST_1 = 200
SUMMON_COST_5 = 900

STAGES: List[dict] = [
    {"stage": 1, "name": "Rừng Khởi Nguyên",   "enemy_id": "leaf_sprout", "enemy_lv": 2,  "gold": 1200,  "diamonds": 40,  "exp": 60},
    {"stage": 2, "name": "Vịnh San Hô",        "enemy_id": "coral_drake", "enemy_lv": 5,  "gold": 2600,  "diamonds": 75,  "exp": 120},
    {"stage": 3, "name": "Đỉnh Sấm Sét",       "enemy_id": "volt_falcon", "enemy_lv": 9,  "gold": 5000,  "diamonds": 120, "exp": 220},
    {"stage": 4, "name": "Đền Thái Dương",     "enemy_id": "solar_griff", "enemy_lv": 14, "gold": 9500,  "diamonds": 200, "exp": 380},
    {"stage": 5, "name": "Đài Phượng Hoàng",   "enemy_id": "aether_phx",  "enemy_lv": 20, "gold": 18000, "diamonds": 350, "exp": 650},
]


class MonsterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    species_id: str
    nickname: str
    element: str
    rarity: str
    level: int
    exp: int
    hp: int
    atk: int
    defense: int
    speed: int
    is_in_team: bool
    skill: str = ""
    color: str = "#38bdf8"
    power: int = 0


class StarterRequest(BaseModel):
    species_id: Literal["ignis_cub", "aqua_fin", "leaf_sprout"]


class SummonRequest(BaseModel):
    count: Literal[1, 5] = 1


class SummonResponse(BaseModel):
    summoned: List[MonsterOut]
    diamonds_left: int
    cost_diamonds: int


class LevelUpResponse(BaseModel):
    monster: MonsterOut
    gold_left: int
    gold_spent: int


class TeamToggleRequest(BaseModel):
    is_in_team: bool


class BattleRequest(BaseModel):
    stage: int = Field(ge=1, le=5)


class BattleTurn(BaseModel):
    turn: int
    attacker: str
    defender: str
    skill: str
    damage: int
    effectiveness: Literal["super", "normal", "resist"]
    defender_hp_left: int
    defender_max_hp: int


class BattleResponse(BaseModel):
    stage: int
    stage_name: str
    victory: bool
    enemy_name: str
    enemy_element: str
    enemy_rarity: str
    enemy_level: int
    turns: List[BattleTurn]
    reward_gold: int
    reward_diamonds: int
    reward_exp: int
    player_level: int
    diamonds: int
    gold: int


def _to_monster_out(m: PlayerMonster) -> MonsterOut:
    sp = SPECIES_BY_ID.get(m.species_id, {})
    power = m.hp + m.atk * 4 + m.defense * 3 + m.speed * 2
    return MonsterOut(
        id=m.id,
        species_id=m.species_id,
        nickname=m.nickname,
        element=m.element,
        rarity=m.rarity,
        level=m.level,
        exp=m.exp,
        hp=m.hp,
        atk=m.atk,
        defense=m.defense,
        speed=m.speed,
        is_in_team=m.is_in_team,
        skill=str(sp.get("skill", "Tấn Công")),
        color=str(sp.get("color", "#38bdf8")),
        power=power,
    )


def _create_monster_from_species(player_id: int, sp: dict, *, in_team: bool) -> PlayerMonster:
    return PlayerMonster(
        player_id=player_id,
        species_id=sp["id"],
        nickname=sp["name"],
        element=sp["element"],
        rarity=sp["rarity"],
        level=1,
        exp=0,
        hp=sp["hp"],
        atk=sp["atk"],
        defense=sp["def"],
        speed=sp["spd"],
        is_in_team=in_team,
    )


def _roll_species(*, guarantee_sr: bool = False) -> dict:
    # Rates: UR 4%, SSR 14%, SR 37%, R 45% (guarantee_sr drops R pool)
    roll = secrets.randbelow(100)
    if guarantee_sr:
        if roll < 8:
            rarity = "UR"
        elif roll < 30:
            rarity = "SSR"
        else:
            rarity = "SR"
    else:
        if roll < 4:
            rarity = "UR"
        elif roll < 18:
            rarity = "SSR"
        elif roll < 55:
            rarity = "SR"
        else:
            rarity = "R"
    pool = [s for s in SPECIES_CATALOG if s["rarity"] == rarity]
    return pool[secrets.randbelow(len(pool))]


def _elem_mult(atk_el: str, def_el: str) -> tuple[float, Literal["super", "normal", "resist"]]:
    if _ADVANTAGE.get(atk_el) == def_el:
        return 1.35, "super"
    if _ADVANTAGE.get(def_el) == atk_el:
        return 0.78, "resist"
    return 1.0, "normal"


@router.get("/catalog")
def get_game_catalog() -> dict:
    return {
        "species": SPECIES_CATALOG,
        "stages": STAGES,
        "summon_cost_1": SUMMON_COST_1,
        "summon_cost_5": SUMMON_COST_5,
    }


@router.get("/monsters", response_model=List[MonsterOut])
def list_my_monsters(
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> List[MonsterOut]:
    rows = db.scalars(
        select(PlayerMonster)
        .where(PlayerMonster.player_id == player.id)
        .order_by(PlayerMonster.is_in_team.desc(), PlayerMonster.level.desc(), PlayerMonster.id.desc())
    ).all()
    return [_to_monster_out(m) for m in rows]


@router.post("/monsters/starter", response_model=MonsterOut, status_code=201)
def claim_starter_monster(
    body: StarterRequest,
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> MonsterOut:
    existing = int(
        db.scalar(select(func.count(PlayerMonster.id)).where(PlayerMonster.player_id == player.id)) or 0
    )
    if existing > 0:
        raise HTTPException(status_code=400, detail="Bạn đã nhận thú khởi đầu rồi")
    sp = SPECIES_BY_ID[body.species_id]
    m = _create_monster_from_species(player.id, sp, in_team=True)
    # Give new trainer a small welcome bonus so they can try summoning & upgrading
    if player.diamonds < 400:
        player.diamonds += 500
    if player.gold < 2000:
        player.gold += 3000
    db.add(m)
    db.commit()
    db.refresh(m)
    return _to_monster_out(m)


@router.post("/monsters/summon", response_model=SummonResponse)
def summon_monsters(
    body: SummonRequest,
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> SummonResponse:
    cost = SUMMON_COST_5 if body.count == 5 else SUMMON_COST_1
    if player.diamonds < cost:
        raise HTTPException(
            status_code=400,
            detail=f"Không đủ Kim cương (cần {cost:,}, hiện có {player.diamonds:,}). Hãy nhập Giftcode hoặc nhận thư GM!",
        )
    team_count = int(
        db.scalar(
            select(func.count(PlayerMonster.id)).where(
                PlayerMonster.player_id == player.id,
                PlayerMonster.is_in_team.is_(True),
            )
        )
        or 0
    )

    player.diamonds -= cost
    created: List[PlayerMonster] = []
    for i in range(body.count):
        # 5x pull guarantees at least SR+ on the 5th slot
        sp = _roll_species(guarantee_sr=(body.count == 5 and i == 4))
        put_in_team = team_count < 3
        if put_in_team:
            team_count += 1
        m = _create_monster_from_species(player.id, sp, in_team=put_in_team)
        db.add(m)
        created.append(m)

    db.commit()
    for m in created:
        db.refresh(m)
    return SummonResponse(
        summoned=[_to_monster_out(m) for m in created],
        diamonds_left=player.diamonds,
        cost_diamonds=cost,
    )


@router.post("/monsters/{monster_id}/levelup", response_model=LevelUpResponse)
def levelup_monster(
    monster_id: int,
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> LevelUpResponse:
    m = db.scalar(
        select(PlayerMonster).where(PlayerMonster.id == monster_id, PlayerMonster.player_id == player.id)
    )
    if m is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy quái thú")
    if m.level >= 100:
        raise HTTPException(status_code=400, detail="Quái thú đã đạt cấp tối đa (Lv.100)")

    gold_cost = 500 * m.level
    if player.gold < gold_cost:
        raise HTTPException(
            status_code=400,
            detail=f"Không đủ Vàng để nâng cấp (cần {gold_cost:,}, hiện có {player.gold:,})",
        )

    rarity_scale = {"R": 1.0, "SR": 1.2, "SSR": 1.45, "UR": 1.75}.get(m.rarity, 1.0)
    player.gold -= gold_cost
    m.level += 1
    m.hp += int(14 * rarity_scale)
    m.atk += int(4 * rarity_scale)
    m.defense += int(3 * rarity_scale)
    m.speed += int(2 * rarity_scale)
    db.commit()
    db.refresh(m)
    return LevelUpResponse(monster=_to_monster_out(m), gold_left=player.gold, gold_spent=gold_cost)


@router.patch("/monsters/{monster_id}/team", response_model=MonsterOut)
def set_monster_team(
    monster_id: int,
    body: TeamToggleRequest,
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> MonsterOut:
    m = db.scalar(
        select(PlayerMonster).where(PlayerMonster.id == monster_id, PlayerMonster.player_id == player.id)
    )
    if m is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy quái thú")
    if body.is_in_team and not m.is_in_team:
        cnt = int(
            db.scalar(
                select(func.count(PlayerMonster.id)).where(
                    PlayerMonster.player_id == player.id,
                    PlayerMonster.is_in_team.is_(True),
                )
            )
            or 0
        )
        if cnt >= 3:
            raise HTTPException(status_code=400, detail="Đội hình ra trận tối đa 3 quái thú")
    m.is_in_team = body.is_in_team
    db.commit()
    db.refresh(m)
    return _to_monster_out(m)


@router.post("/battle/fight", response_model=BattleResponse)
def fight_stage(
    body: BattleRequest,
    player: PlayerAccount = Depends(get_current_player),
    db: Session = Depends(get_db),
) -> BattleResponse:
    stage_cfg = next((s for s in STAGES if s["stage"] == body.stage), None)
    if stage_cfg is None:
        raise HTTPException(status_code=404, detail="Ải không tồn tại")

    team = list(
        db.scalars(
            select(PlayerMonster)
            .where(PlayerMonster.player_id == player.id, PlayerMonster.is_in_team.is_(True))
            .order_by(PlayerMonster.speed.desc())
        ).all()
    )
    if not team:
        all_m = list(
            db.scalars(
                select(PlayerMonster)
                .where(PlayerMonster.player_id == player.id)
                .order_by(PlayerMonster.level.desc())
                .limit(3)
            ).all()
        )
        if not all_m:
            raise HTTPException(status_code=400, detail="Bạn chưa có quái thú nào — hãy chọn Thú Khởi Đầu trước!")
        team = all_m

    enemy_sp = SPECIES_BY_ID[stage_cfg["enemy_id"]]
    elv = int(stage_cfg["enemy_lv"])
    r_mult = {"R": 1.0, "SR": 1.2, "SSR": 1.4, "UR": 1.65}[enemy_sp["rarity"]]
    enemy_max_hp = int((enemy_sp["hp"] + (elv - 1) * 16 * r_mult) * 1.45)
    enemy_hp = enemy_max_hp
    enemy_atk = int(enemy_sp["atk"] + (elv - 1) * 3.8 * r_mult)
    enemy_def = int(enemy_sp["def"] + (elv - 1) * 2.5 * r_mult)

    fighters = [
        {
            "m": m,
            "name": m.nickname,
            "el": m.element,
            "skill": str(SPECIES_BY_ID.get(m.species_id, {}).get("skill", "Tấn Công")),
            "hp": m.hp,
            "max_hp": m.hp,
            "atk": m.atk,
            "def": m.defense,
        }
        for m in team
    ]

    turns: List[BattleTurn] = []
    turn_no = 0
    while enemy_hp > 0 and any(f["hp"] > 0 for f in fighters) and turn_no < 30:
        turn_no += 1
        # Player team strikes
        for f in fighters:
            if f["hp"] <= 0 or enemy_hp <= 0:
                continue
            mult, eff = _elem_mult(f["el"], enemy_sp["element"])
            variance = 0.92 + (secrets.randbelow(17) / 100.0)
            raw = max(8, int((f["atk"] * 1.55 - enemy_def * 0.45) * mult * variance))
            enemy_hp = max(0, enemy_hp - raw)
            turns.append(
                BattleTurn(
                    turn=turn_no,
                    attacker=f["name"],
                    defender=f"Boss {enemy_sp['name']}",
                    skill=f["skill"],
                    damage=raw,
                    effectiveness=eff,
                    defender_hp_left=enemy_hp,
                    defender_max_hp=enemy_max_hp,
                )
            )
        if enemy_hp <= 0:
            break
        # Boss counter-attacks front-most surviving fighter
        target = next((f for f in fighters if f["hp"] > 0), None)
        if target is None:
            break
        mult, eff = _elem_mult(enemy_sp["element"], target["el"])
        variance = 0.92 + (secrets.randbelow(17) / 100.0)
        raw = max(6, int((enemy_atk * 1.35 - target["def"] * 0.5) * mult * variance))
        target["hp"] = max(0, target["hp"] - raw)
        turns.append(
            BattleTurn(
                turn=turn_no,
                attacker=f"Boss {enemy_sp['name']}",
                defender=target["name"],
                skill=str(enemy_sp["skill"]),
                damage=raw,
                effectiveness=eff,
                defender_hp_left=target["hp"],
                defender_max_hp=target["max_hp"],
            )
        )

    victory = enemy_hp <= 0
    r_gold = int(stage_cfg["gold"]) if victory else int(stage_cfg["gold"] * 0.2)
    r_dia = int(stage_cfg["diamonds"]) if victory else 0
    r_exp = int(stage_cfg["exp"]) if victory else int(stage_cfg["exp"] * 0.25)

    player.gold += r_gold
    player.diamonds += r_dia
    # Distribute EXP to participating team monsters & bump trainer level periodically
    for m in team:
        m.exp += r_exp
        while m.exp >= m.level * 100 and m.level < 100:
            m.exp -= m.level * 100
            m.level += 1
            rs = {"R": 1.0, "SR": 1.2, "SSR": 1.45, "UR": 1.75}.get(m.rarity, 1.0)
            m.hp += int(14 * rs)
            m.atk += int(4 * rs)
            m.defense += int(3 * rs)
            m.speed += int(2 * rs)
    if victory and player.level < max(m.level for m in team) + 1:
        player.level += 1

    db.commit()
    db.refresh(player)
    return BattleResponse(
        stage=body.stage,
        stage_name=str(stage_cfg["name"]),
        victory=victory,
        enemy_name=str(enemy_sp["name"]),
        enemy_element=str(enemy_sp["element"]),
        enemy_rarity=str(enemy_sp["rarity"]),
        enemy_level=elv,
        turns=turns,
        reward_gold=r_gold,
        reward_diamonds=r_dia,
        reward_exp=r_exp,
        player_level=player.level,
        diamonds=player.diamonds,
        gold=player.gold,
    )
