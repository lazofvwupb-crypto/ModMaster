"""角色识别 + 同角色/同模型查重（贯彻「一个角色只留一个 Mod」原则）。

识别思路（不依赖任何外部数据，纯本地）：
1. 手动标记：Mod 根目录 ``.modmaster_state.json`` 的 ``char_override``（用户标记后直接采用）；
2. 文件夹名 / 压缩包名：角色中英文名、常见别称直接匹配（精确 +7，包含 +4）；
3. 模型 hash：活动 INI 里的 ``hash = XXXXXXXX`` 命中内置角色哈希库
   （vendor/orfix/knowledge/character_database.json，老哈希先经 GIFix 映射链推到 7.2）
   → +9、高置信度（与文件名/文本里有没有角色名无关）；
4. Mod 内容：活动 INI 文本、INI 文件名与 include 引用、全部文件/目录相对名
   （camelCase 拆分、去分隔符小写后做别名子串计数，上限 +6）。

查重：识别出的角色相同（仅双方都是高置信度时成立），或活动 INI 中的模型 hash 高度重合 → 判定为重复。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Iterable

from . import config, scanner


def _c(cid: str, cn: str, en: str, *extra: str) -> dict:
    aliases = list(dict.fromkeys([a for a in (cn, en, *extra) if a]))
    return {"id": cid, "cn": cn, "en": en, "aliases": aliases}


# 角色词典：中文名 / 英文名 / 别名（日文、韩文、别称、常见拼写）
CHARACTERS: list[dict] = [
    _c("traveler", "旅行者", "Traveler", "空", "荧", "Aether", "Lumine", "男主", "女主",
       "男旅行者", "女旅行者", "TravelerBoy", "TravelerGirl", "龙哥", "龙妹"),
    _c("amber", "安柏", "Amber", "アンバー", "앰버"),
    _c("kaeya", "凯亚", "Kaeya", "カーヤ", "케이아"),
    _c("lisa", "丽莎", "Lisa", "リサ", "리사"),
    _c("barbara", "芭芭拉", "Barbara", "バーバラ", "바바라"),
    _c("diluc", "迪卢克", "Diluc", "ディルック", "디루크"),
    _c("jean", "琴", "Jean", "ジン", "진"),
    _c("venti", "温迪", "Venti", "ウェンティ", "벤티"),
    _c("xiangling", "香菱", "Xiangling", "シャンリン", "향릉"),
    _c("beidou", "北斗", "Beidou", "ベイドウ", "북두"),
    _c("xingqiu", "行秋", "Xingqiu", "シンギュウ", "행추"),
    _c("chongyun", "重云", "Chongyun", "重雲", "チョウウン", "중운"),
    _c("ningguang", "凝光", "Ningguang", "ニングアン", "응광"),
    _c("fischl", "菲谢尔", "Fischl", "菲謝爾", "フィッシュル", "피슬"),
    _c("bennett", "班尼特", "Bennett", "ベネット", "베넷"),
    _c("noelle", "诺艾尔", "Noelle", "諾艾爾", "ノエル", "노엘"),
    _c("razor", "雷泽", "Razor", "雷澤", "レザー", "레이저"),
    _c("sucrose", "砂糖", "Sucrose", "スクロース", "설탕"),
    _c("mona", "莫娜", "Mona", "モナ", "모나"),
    _c("qiqi", "七七", "Qiqi", "チチ", "칠칠"),
    _c("keqing", "刻晴", "Keqing", "刻情", "ケチン", "각청"),
    _c("klee", "可莉", "Klee", "クレー", "클레"),
    _c("tartaglia", "达达利亚", "Tartaglia", "達達利亞", "公子", "Childe", "タルタリヤ", "타르탈리아"),
    _c("xiao", "魈", "Xiao", "ショウ", "샤오"),
    _c("ganyu", "甘雨", "Ganyu", "カンウ", "간유"),
    _c("hutao", "胡桃", "Hu Tao", "フータオ", "호두"),
    _c("zhongli", "钟离", "Zhongli", "鍾離", "ジョンリ", "종려"),
    _c("albedo", "阿贝多", "Albedo", "阿貝多", "アルベド", "알베도"),
    _c("ayaka", "神里绫华", "Kamisato Ayaka", "绫华", "綾華", "神里绫华", "神里綾華",
       "Ayaka", "アヤカ", "아야카"),
    _c("yoimiya", "宵宫", "Yoimiya", "宵宮", "ヨイミヤ", "요이미야"),
    _c("sayu", "早柚", "Sayu", "サユ", "사유"),
    _c("thoma", "托马", "Thoma", "托馬", "トーマ", "토마"),
    _c("gorou", "五郎", "Gorou", "ゴロウ", "고로"),
    _c("kokomi", "珊瑚宫心海", "Sangonomiya Kokomi", "心海", "珊瑚宮心海", "Kokomi", "ココミ", "코코미"),
    _c("sara", "九条裟罗", "Kujou Sara", "裟罗", "九條裟羅", "Sara", "サラ", "사라"),
    _c("raiden", "雷电将军", "Raiden Shogun", "雷神", "雷电将军", "雷電將軍", "影", "雷电影",
       "Raiden", "RaidenShogun", "ライデン", "라이덴"),
    _c("itto", "荒泷一斗", "Arataki Itto", "一斗", "荒瀧一斗", "Itto", "イト", "이토"),
    _c("shinobu", "久岐忍", "Kuki Shinobu", "久岐忍", "Shinobu", "クキ", "시노부"),
    _c("yae", "八重神子", "Yae Miko", "八重神子", "八重", "神子", "YaeMiko", "yae", "ヤエ", "야에"),
    _c("ayato", "神里绫人", "Kamisato Ayato", "绫人", "綾人", "Ayato", "アヤト", "아야토"),
    _c("yelan", "夜兰", "Yelan", "夜蘭", "イェラン", "예란"),
    _c("yunjin", "云堇", "Yun Jin", "雲堇", "YunJin", "ウンキン", "윤진"),
    _c("shenhe", "申鹤", "Shenhe", "申鶴", "シェンフー", "신학"),
    _c("heizou", "鹿野院平藏", "Shikanoin Heizou", "平藏", "Heizou", "ヘイゾウ", "헤이조"),
    _c("tighnari", "提纳里", "Tighnari", "提納里", "ティナリ", "티나리"),
    _c("collei", "柯莱", "Collei", "柯萊", "コレイ", "콜레이"),
    _c("dori", "多莉", "Dori", "ドリ", "도리"),
    _c("candace", "坎蒂丝", "Candace", "坎蒂絲", "キャンディス", "캔디스"),
    _c("layla", "莱依拉", "Layla", "萊依拉", "ライラ", "레일라"),
    _c("nilou", "妮露", "Nilou", "ニル", "닐루"),
    _c("nahida", "纳西妲", "Nahida", "納西妲", "小草神", "草神", "小吉祥草王", "Kusanali",
       "ナヒーダ", "나히다"),
    _c("cyno", "赛诺", "Cyno", "賽諾", "サイノ", "사이노"),
    _c("alhaitham", "艾尔海森", "Alhaitham", "艾爾海森", "アルハイゼン", "알하이탐"),
    _c("dehya", "迪希雅", "Dehya", "ディヒャ", "디히야"),
    _c("faruzan", "珐露珊", "Faruzan", "琺露珊", "ファルザン", "파루잔"),
    _c("wanderer", "流浪者", "Wanderer", "散兵", "放浪者", "国崩", "斯卡拉姆齐", "Scaramouche",
       "スカラマシュ", "방랑자"),
    _c("kaveh", "卡维", "Kaveh", "卡維", "カーヴェ", "카베"),
    _c("baizhu", "白术", "Baizhu", "白朮", "バイジュ", "백출"),
    _c("kirara", "绮良良", "Kirara", "綺良良", "キララ", "키라라"),
    _c("lyney", "林尼", "Lyney", "リネ", "리니"),
    _c("lynette", "琳妮特", "Lynette", "リネット", "리넷"),
    _c("freminet", "菲米尼", "Freminet", "フリミネ", "프레미네"),
    _c("neuvillette", "那维莱特", "Neuvillette", "那維萊特", "ヌヴィレット", "느비예트"),
    _c("wriothesley", "莱欧斯利", "Wriothesley", "萊歐斯利", "リオセスリ", "라이오슬리"),
    _c("furina", "芙宁娜", "Furina", "芙寧娜", "水神", "フリーナ", "푸리나"),
    _c("charlotte", "夏洛蒂", "Charlotte", "シャルロット", "샤를로트"),
    _c("navia", "娜维娅", "Navia", "娜維婭", "ナヴィア", "나비아"),
    _c("chevreuse", "夏沃蕾", "Chevreuse", "シュヴルーズ", "슈브르즈"),
    _c("xianyun", "闲云", "Xianyun", "閒雲", "留云借风真君", "流云借风真君", "閑雲", "시엔윈"),
    _c("gaming", "嘉明", "Gaming", "ガミン", "가명"),
    _c("chiori", "千织", "Chiori", "千織", "チオリ", "치오리"),
    _c("arlecchino", "阿蕾奇诺", "Arlecchino", "阿蕾奇諾", "仆人", "僕人", "アルレッキーノ", "아를레키노"),
    _c("clorinde", "克洛琳德", "Clorinde", "クロリンデ", "클로린드"),
    _c("sigewinne", "希格雯", "Sigewinne", "シグウィン", "시그윈"),
    _c("emilie", "艾梅莉埃", "Emilie", "エミリエ", "에밀리"),
    _c("kinich", "基尼奇", "Kinich", "キニチ", "키니치"),
    _c("mualani", "玛拉妮", "Mualani", "マルラニ", "무알라니"),
    _c("xilonen", "希诺宁", "Xilonen", "シロネン", "시로넨"),
    _c("chasca", "恰斯卡", "Chasca", "チャスカ", "차스카"),
    _c("ororon", "欧洛伦", "Ororon", "オロルン", "오로론"),
    _c("mavuika", "玛薇卡", "Mavuika", "マヴイカ", "마비카"),
    _c("citlali", "茜特菈莉", "Citlali", "シトラリ", "시틀라리"),
    _c("lanyan", "蓝砚", "Lan Yan", "藍硯", "ラン・ヤン", "난옌"),
    _c("mizuki", "梦见月瑞希", "Yumemizuki Mizuki", "夢見月瑞希", "瑞希", "ミズキ", "미즈키"),
    _c("varesa", "瓦蕾莎", "Varesa", "瓦雷莎", "ヴァレサ", "바레사"),
    _c("iansan", "伊安珊", "Iansan", "イアンサン", "이안산"),
    _c("escoffier", "爱可菲", "Escoffier", "愛可菲", "エスコフィエ", "에스코피에"),
    _c("skirk", "丝柯克", "Skirk", "絲柯克", "スカーク", "스커크"),
    # 补齐的经典角色（v1.1.11）
    _c("eula", "优菈", "Eula", "優菈", "エウルア", "유라"),
    _c("kazuha", "枫原万叶", "Kaedehara Kazuha", "楓原萬葉", "万叶", "萬葉", "Kazuha", "カズハ", "카에데하라 카즈하", "카즈하"),
    _c("diona", "迪奥娜", "Diona", "迪奧娜", "ディオナ", "디오나"),
    _c("rosaria", "罗莎莉亚", "Rosaria", "羅莎莉亞", "ロサリア", "로자리아"),
    _c("xinyan", "辛焱", "Xinyan", "シンエン", "신염"),
    _c("yanfei", "烟绯", "Yanfei", "煙緋", "エンヒ", "연비"),
    _c("yaoyao", "瑶瑶", "Yaoyao", "瑤瑤", "Yao Yao", "ヨォーヨ", "요요"),
    _c("mika", "米卡", "Mika", "ミカ", "미카"),
    _c("aloy", "埃洛伊", "Aloy", "アーロイ", "에일로이"),
    _c("sethos", "赛索斯", "Sethos", "賽索斯", "セトス", "세토스"),
    # 挪德卡莱 / 新版本角色（6.x–7.x）
    _c("odette", "奥黛塔", "Odette", "奧黛塔", "オデット", "오데트"),
    _c("vesna", "薇斯纳", "Vesna", "薇斯納", "ヴェスナ", "베스나"),
    _c("durin", "杜林", "Durin", "두린", "듀린", "デュリン"),
    _c("flins", "菲林斯", "Flins", "フィリンス"),
    _c("aino", "爱诺", "Aino", "愛諾", "アイノ", "아이노"),
    _c("helia", "赫丽娅", "Helia", "赫麗婭", "ヘリア", "헬리아"),
    _c("linnea", "莉奈娅", "Linnea", "莉奈婭", "リンネア", "리네아"),
    _c("ineffa", "伊涅芙", "Ineffa", "イネファ", "이네파"),
    _c("lauma", "菈乌玛", "Lauma", "菈烏瑪", "ラウマ", "라우마"),
    _c("nefer", "奈芙尔", "Nefer", "奈芙爾", "ネフェル", "네페르"),
    _c("varka", "法尔伽", "Varka", "ヴァルカ", "바르카"),
    _c("nicole", "尼可", "Nicole", "ニコ", "니콜"),
    # 愚人众 / 其他常见 mod 角色名
    _c("rhinedottir", "莱茵多特", "Rhinedottir", "萊茵多特", "莱茵", "ラインドット", "라인도트"),
    _c("dottore", "多托雷", "Dottore", "博士", "Il Dottore", "ドットーレ", "도토레"),
    _c("columbina", "哥伦比娅", "Columbina", "哥倫比婭", "少女", "コロンビーナ", "콜롬비나"),
    _c("sandrone", "桑多涅", "Sandrone", "サンドローネ", "산드로네"),
    _c("capitano", "卡皮塔诺", "Capitano", "队长", "隊長", "カピターノ", "카피타노"),
    _c("pulcinella", "普契涅拉", "Pulcinella", "プッチネッラ", "풀치넬라"),
    _c("pantalone", "潘塔罗涅", "Pantalone", "パンタローネ", "판탈로네"),
    _c("pierro", "皮耶罗", "Pierro", "ピエロ", "피에로"),
    _c("signora", "罗莎琳", "Signora", "女士", "ロザリン", "로자린"),
    _c("alice", "艾莉丝", "Alice", "艾莉絲", "爱丽丝", "愛麗絲", "アリス", "앨리스"),
]

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_NON_WORD = re.compile(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]+")


def _norm(text: str) -> str:
    """camelCase 拆分 → 小写 → 去掉一切分隔符（中/日/韩字符保留）。"""
    s = _CAMEL.sub(" ", str(text))
    s = s.lower()
    return _NON_WORD.sub("", s)


def _alias_list(ch: dict) -> list[tuple[str, str]]:
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for raw in ch["aliases"]:
        a = _norm(raw)
        if a and a not in seen:
            seen.add(a)
            out.append((raw, a))
    return out


for _ch in CHARACTERS:
    _ch["_aliases"] = _alias_list(_ch)

_BY_ID: dict[str, dict] = {_ch["id"]: _ch for _ch in CHARACTERS}


def _evidence(root: Path) -> str:
    """收集用于角色识别的文本证据：相对路径名（含禁用文件）+ 活动 INI 文本。

    隐藏文件/目录（名字以 ``.`` 开头，例如分享站写入的 ``.nahidamd`` 标记、
    ``.modmaster_state.json``）与角色无关，不计入证据——曾因这类文件里恰好
    含有角色名片段，把多个不同 Mod 误判成同一个角色。
    """
    parts: list[str] = []
    try:
        for p in scanner.walk_files(root, include_disabled=True, max_depth=4):
            try:
                rel_parts = p.relative_to(root).parts
            except ValueError:
                rel_parts = (p.name,)
            if any(part.startswith(".") for part in rel_parts):
                continue
            parts.append("/".join(rel_parts))
    except OSError:
        pass
    for ini in scanner.iter_active_inis(root):
        try:
            txt = ini.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        parts.append(txt[:300000])
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 手动标记（.modmaster_state.json → char_override）
# ---------------------------------------------------------------------------
STATE_FILE = ".modmaster_state.json"


def _state_path(root: Path) -> Path:
    return Path(root) / STATE_FILE


def get_character_override(root: Path | str | None) -> str | None:
    """读取手动标记的角色（.modmaster_state.json → char_override）。"""
    if root is None:
        return None
    try:
        p = _state_path(Path(root))
        if not p.is_file():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    cid = data.get("char_override") if isinstance(data, dict) else None
    return cid if isinstance(cid, str) and cid in _BY_ID else None


def set_character_override(root: Path | str, char_id: str | None) -> None:
    """写入 / 清除手动标记的角色（char_id=None 表示清除，其他字段保留）。"""
    r = Path(root)
    p = _state_path(r)
    state: dict = {}
    try:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                state = data
    except (OSError, ValueError):
        state = {}
    if char_id and char_id in _BY_ID:
        state["char_override"] = char_id
    else:
        state.pop("char_override", None)
    if state:
        p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        try:
            p.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# 角色哈希指纹（内置 character_database.json → hash → 角色）
# ---------------------------------------------------------------------------
_HASH_MAPS: dict[str, dict[str, str]] | None = None
_HASH_INDEX: dict[str, set[str]] | None = None
_HASH_VERSION_ORDER = ("4.1", "4.3", "4.4-4.7", "5.4", "7.2")
_CHAR_DB_PATH = (Path(__file__).resolve().parent.parent / "vendor" / "orfix" / "knowledge"
                 / "character_database.json")


def _match_pcd_char(raw: str) -> str | None:
    """把角色数据库里的模型名（如 NingguangOrchid / MavuikaHair）映射到词典角色 id。"""
    n = _norm(raw)
    if not n:
        return None
    best: tuple[int, str] | None = None
    for ch in CHARACTERS:
        for _raw, a in ch["_aliases"]:
            if len(a) < 3:
                continue
            if n == a:
                return ch["id"]
            if a in n and (best is None or len(a) > best[0]):
                best = (len(a), ch["id"])
    return best[1] if best else None


def _hash_maps() -> dict[str, dict[str, str]]:
    global _HASH_MAPS
    if _HASH_MAPS is None:
        try:
            from . import hashfix
            _HASH_MAPS = hashfix.load_maps().get("maps") or {}
        except Exception:
            _HASH_MAPS = {}
    return _HASH_MAPS


def _chain_hash(h: str) -> str:
    """把老版本哈希沿 GIFix 映射链推到 7.2 新哈希（推不动原样返回）。"""
    maps = _hash_maps()
    for _ in range(4):
        for ver in _HASH_VERSION_ORDER:
            m = maps.get(ver) or {}
            if h in m:
                h = m[h]
                break
        else:
            return h
    return h


def hash_character_index() -> dict[str, set[str]]:
    """模型 hash → 角色 id 集合（来自内置 character_database.json，7.2 哈希）。"""
    global _HASH_INDEX
    if _HASH_INDEX is not None:
        return _HASH_INDEX
    idx: dict[str, set[str]] = {}
    try:
        db = json.loads(_CHAR_DB_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        db = {}
    for ent in db.get("entries") or []:
        try:
            h, cat, name = ent[0], ent[1], ent[2]
        except (IndexError, TypeError):
            continue
        if cat == "PlayerCharacterData":
            raw = name.split("/")[2] if name.count("/") >= 3 else name
        elif cat == "Characters":
            raw = name
        else:
            continue
        cid = _match_pcd_char(raw)
        if cid:
            idx.setdefault(str(h).lower(), set()).add(cid)
    _HASH_INDEX = idx
    return idx


_HASH_WEIGHT = 9


def identify(names: Iterable[str] | str, root: Path | str | None = None) -> dict:
    """识别一个 Mod 对应的角色。

    证据来源（权重从高到低）：
    1. 手动标记（.modmaster_state.json 的 char_override）→ 直接采用；
    2. 文件夹名 / 压缩包名：角色中英文名、常见别称（精确 +7，包含 +4）；
    3. 模型 hash：命中内置角色哈希库（老哈希先经 GIFix 映射到 7.2）→ +9、高置信度；
    4. 内容：活动 INI 文本与全部文件/目录相对名做别名子串计数（上限 +6）。

    返回：char_id / name / en / label / score / confidence / reasons / candidates
    """
    if isinstance(names, (str, Path)):
        names = [names]
    names = [str(n) for n in names if n]
    root_path = Path(root) if root is not None else None
    override = get_character_override(root_path) if root_path is not None else None
    if override:
        ch = _BY_ID.get(override)
        if ch is not None:
            return {
                "char_id": ch["id"], "name": ch["cn"], "en": ch["en"],
                "label": f"{ch['cn']} {ch['en']}".strip(), "score": 99,
                "confidence": "high", "reasons": [f"手动标记：{ch['cn']}"],
                "candidates": [],
            }
    folder_norm = _norm(" ".join(names))
    text_norm = ""
    hash_hits: dict[str, set[str]] = {}
    if root_path is not None and root_path.is_dir():
        try:
            text_norm = _norm(_evidence(root_path))
        except OSError:
            text_norm = ""
        try:
            idx = hash_character_index()
            for h in active_hashes(root_path):
                for cand in (h, _chain_hash(h)):
                    cids = idx.get(cand)
                    if cids and len(cids) == 1:
                        hash_hits.setdefault(next(iter(cids)), set()).add(h)
                        break
        except Exception:
            hash_hits = {}
    cands: list[dict] = []
    for idx_, ch in enumerate(CHARACTERS):
        f_score = 0
        f_aliases: list[str] = []
        for raw, a in ch["_aliases"]:
            if len(a) <= 1:
                # 单字别名（琴/空/荧/影…）只允许文件夹名精确匹配，避免误判
                if folder_norm == a:
                    f_score = max(f_score, 7)
                    f_aliases.append(raw)
                continue
            if folder_norm == a:
                f_score = max(f_score, 7)
                f_aliases.append(raw)
            elif a in folder_norm:
                f_score = max(f_score, 4)
                f_aliases.append(raw)
        c_hits = 0
        c_aliases: list[str] = []
        if text_norm:
            for raw, a in ch["_aliases"]:
                if len(a) <= 1:
                    continue
                n = text_norm.count(a)
                if n:
                    c_hits += n
                    c_aliases.append(raw)
        c_score = min(c_hits, 6)
        h_hits = len(hash_hits.get(ch["id"], ()))
        h_score = _HASH_WEIGHT if h_hits else 0
        total = f_score + c_score + h_score
        if total <= 0:
            continue
        reasons: list[str] = []
        if h_hits:
            reasons.append(f"哈希匹配（{h_hits} 个模型 hash）")
        if f_aliases:
            reasons.append("名称匹配：" + "、".join(f_aliases[:3]))
        if c_aliases:
            reasons.append("内容匹配：" + "、".join(c_aliases[:4]) + (f"（{c_hits} 处）" if c_hits > 1 else ""))
        cands.append({
            "char_id": ch["id"], "name": ch["cn"], "en": ch["en"], "label": f"{ch['cn']} {ch['en']}".strip(),
            "score": total, "folder_score": f_score, "content_hits": c_hits,
            "hash_hits": h_hits, "reasons": reasons, "_idx": idx_,
        })
    if not cands:
        return {"char_id": None, "name": "未识别角色", "en": "", "label": "未识别角色", "score": 0,
                "confidence": "none", "reasons": [], "candidates": []}
    cands.sort(key=lambda x: (-x["score"], -x["folder_score"], -x["hash_hits"], x["_idx"]))
    top = cands[0]
    if top["folder_score"] > 0 or top["hash_hits"] > 0 or top["content_hits"] >= 3:
        conf = "high"
    elif top["content_hits"] >= 2:
        conf = "medium"
    else:
        conf = "low"
    if conf == "low":
        # 只有 1 处弱提及（某个无关文件/文本里恰好出现角色名）：证据不足，不指定
        # 角色，避免把不同角色误判成同一个人。
        return {
            "char_id": None, "name": "未识别角色", "en": "", "label": "未识别角色",
            "score": top["score"], "confidence": "low",
            "reasons": [f"弱证据（仅 1 处提及「{top['name']}」），未识别"],
            "candidates": [
                {"char_id": c["char_id"], "name": c["name"], "score": c["score"]}
                for c in cands[:3]
            ],
        }
    out = {k: v for k, v in top.items() if not k.startswith("_")}
    out["confidence"] = conf
    out["candidates"] = [
        {"char_id": c["char_id"], "name": c["name"], "score": c["score"]}
        for c in cands[1:4]
    ]
    return out


def char_label(char: dict | None) -> str:
    if not char:
        return "未识别角色"
    return char.get("label") or f"{char.get('name', '')} {char.get('en', '')}".strip() or "未识别角色"


# ---------------------------------------------------------------------------
# 哈希提取
# ---------------------------------------------------------------------------
_HASH_RE = re.compile(r"(?im)^\s*hash\s*=\s*([0-9a-f]{8})\b")


def active_hashes(root: Path | str) -> set[str]:
    """活动 INI 中声明的模型 hash 集合（小写 8 位十六进制）。"""
    root = Path(root)
    out: set[str] = set()
    for ini in scanner.iter_active_inis(root):
        try:
            txt = ini.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in _HASH_RE.finditer(txt):
            out.add(m.group(1).lower())
    return out


def _hash_overlap(a: set[str], b: set[str]) -> int:
    """两个 hash 集合是否属于「同模型」：完全相同，或重合数≥2 且占较小集合 60% 以上。"""
    if not a or not b:
        return 0
    inter = a & b
    if not inter:
        return 0
    if a == b:
        return len(inter)
    mn = min(len(a), len(b))
    if len(inter) >= 2 and len(inter) >= 0.6 * mn:
        return len(inter)
    return 0


# ---------------------------------------------------------------------------
# 查重
# ---------------------------------------------------------------------------
def _mod_meta(path: Path) -> dict:
    st = scanner.quick_stats(path)
    ch = identify([path.name], path)
    hashes = active_hashes(path)
    return {
        "name": path.name,
        "path": str(path),
        "enabled": st["active_inis"] > 0,
        "active_inis": st["active_inis"],
        "size_text": st["size_text"],
        "dds": st["dds"],
        "char": ch,
        "char_id": ch.get("char_id"),
        "char_name": ch.get("name", "未识别角色"),
        "hashes": hashes,
    }


def _hash_reason(n_new: int, n_old: int) -> str:
    return f"同模型：模型 hash 重合 {n_new}/{n_old}"


def scan_duplicates(mods_dir: Path | str | None = None) -> dict:
    """扫描 Mods 下所有 Mod，按角色 / 模型 hash 分组找出重复。"""
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    metas = [_mod_meta(p) for p in scanner.list_mod_dirs(md)]
    n = len(metas)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pair_reasons: dict[tuple[int, int], list[str]] = {}
    for i in range(n):
        for j in range(i + 1, n):
            a, b = metas[i], metas[j]
            reasons: list[str] = []
            if (a["char_id"] and a["char_id"] == b["char_id"]
                    and a["char"].get("confidence") == "high"
                    and b["char"].get("confidence") == "high"):
                reasons.append(f"同角色：{a['char_name']} {a['char'].get('en', '')}".strip())
            inter = _hash_overlap(a["hashes"], b["hashes"])
            if inter:
                mn = min(len(a["hashes"]), len(b["hashes"]))
                reasons.append(f"同模型：模型 hash 重合 {inter}/{mn}")
            if reasons:
                union(i, j)
                pair_reasons[(i, j)] = reasons

    buckets: dict[int, list[int]] = {}
    for i in range(n):
        buckets.setdefault(find(i), []).append(i)
    groups: list[dict] = []
    members_in_groups: set[int] = set()
    for root_idx, idxs in buckets.items():
        if len(idxs) < 2:
            continue
        members_in_groups.update(idxs)
        # 组内所有 pair 原因
        reasons_all: list[str] = []
        for ii in range(len(idxs)):
            for jj in range(ii + 1, len(idxs)):
                for r in pair_reasons.get((idxs[ii], idxs[jj]), []):
                    if r not in reasons_all:
                        reasons_all.append(r)
        # 主要角色：出现次数最多且分数最高
        char_count: dict[str, int] = {}
        for i in idxs:
            cid = metas[i]["char_id"]
            if cid:
                char_count[cid] = char_count.get(cid, 0) + 1
        main_char = None
        if char_count:
            best_cid = sorted(char_count.items(), key=lambda kv: (-kv[1],))[0][0]
            for i in idxs:
                if metas[i]["char_id"] == best_cid:
                    main_char = metas[i]["char"]
                    break
        enabled_count = sum(1 for i in idxs if metas[i]["enabled"])
        conflict = enabled_count >= 2
        members = []
        for i in idxs:
            m = metas[i]
            m_reasons: list[str] = []
            for j in idxs:
                if j == i:
                    continue
                for r in pair_reasons.get((min(i, j), max(i, j)), []):
                    if r not in m_reasons:
                        m_reasons.append(r)
            members.append({
                "name": m["name"], "path": m["path"], "enabled": m["enabled"],
                "active_inis": m["active_inis"], "size_text": m["size_text"],
                "char": m["char"], "char_id": m["char_id"], "char_name": m["char_name"],
                "reasons": m_reasons, "hashes": len(m["hashes"]),
            })
        members.sort(key=lambda x: (not x["enabled"], x["name"].lower()))
        reason_kind = "character" if any(r.startswith("同角色") for r in reasons_all) else "model"
        if any(r.startswith("同角色") for r in reasons_all) and any(r.startswith("同模型") for r in reasons_all):
            reason_kind = "both"
        groups.append({
            "id": (main_char.get("char_id") if main_char else "model") + f"__{idxs[0]}",
            "character": main_char,
            "char_name": main_char["name"] if main_char else "模型相同",
            "title": (f"{main_char['name']} {main_char.get('en', '')}".strip() if main_char else "同模型 Mod"),
            "reason_kind": reason_kind,
            "reasons": reasons_all,
            "members": members,
            "enabled_count": enabled_count,
            "conflict": conflict,
            "status_text": ("⚠ 冲突：同角色启用多份" if conflict else
                            ("已符合一个 Mod 原则" if enabled_count == 1 else "均已禁用")),
        })
    # 组排序：冲突优先，其次按角色名
    groups.sort(key=lambda g: (not g["conflict"], -len(g["members"]), g["title"]))
    assignments = [{
        "name": m["name"], "path": m["path"], "enabled": m["enabled"],
        "active_inis": m["active_inis"], "size_text": m["size_text"],
        "char_id": m["char_id"], "char_name": m["char_name"],
        "char_label": char_label(m["char"]), "confidence": m["char"].get("confidence", "none"),
        "hashes": len(m["hashes"]),
    } for m in metas]
    unknown = [m["name"] for m in metas if not m["char_id"]]
    conflict_groups = [g["title"] for g in groups if g["conflict"]]
    return {
        "mods_dir": str(md),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "groups": groups,
        "assignments": assignments,
        "unknown": unknown,
        "conflict_groups": conflict_groups,
        "summary": {
            "mods": n,
            "identified": n - len(unknown),
            "duplicate_groups": len(groups),
            "conflict_groups": len(conflict_groups),
            "duplicate_mods": len(members_in_groups),
        },
    }


def find_import_duplicates(
    root: Path | str,
    names: Iterable[str] | str,
    mods_dir: Path | str | None = None,
    exclude: Iterable[str] | None = None,
) -> dict:
    """导入前查重：新 Mod（已修复的 staging 目录）是否与已安装 Mod 同角色 / 同模型。"""
    md = Path(mods_dir) if mods_dir else config.MODS_DIR
    if isinstance(names, (str, Path)):
        names = [names]
    names = [str(n) for n in names if n]
    excluded = {str(x) for x in (exclude or ())}
    new_name = names[0] if names else Path(root).name
    new_char = identify(names, root)
    new_hashes = active_hashes(root)
    matches: list[dict] = []
    for p in scanner.list_mod_dirs(md):
        if p.name in excluded:
            continue
        m = _mod_meta(p)
        reasons: list[str] = []
        if (new_char.get("char_id") and new_char["char_id"] == m["char_id"]
                and new_char.get("confidence") == "high"
                and m["char"].get("confidence") == "high"):
            reasons.append(f"同角色：{new_char['name']} {new_char.get('en', '')}".strip())
        inter = _hash_overlap(new_hashes, m["hashes"])
        if inter:
            mn = min(len(new_hashes), len(m["hashes"]))
            reasons.append(f"同模型：模型 hash 重合 {inter}/{mn}")
        if not reasons:
            continue
        matches.append({
            "name": m["name"], "path": m["path"], "enabled": m["enabled"],
            "active_inis": m["active_inis"], "size_text": m["size_text"],
            "char": m["char"], "char_name": m["char_name"], "reasons": reasons,
            "hashes": len(m["hashes"]),
            "char_label": f"{m['char_name']} {m['char'].get('en', '')}".strip(),
        })
    matches.sort(key=lambda x: (not x["enabled"], x["name"].lower()))
    return {
        "new_name": new_name,
        "character": new_char,
        "char_name": new_char.get("name", "未识别角色"),
        "char_label": char_label(new_char),
        "matches": matches,
        "hash_count": len(new_hashes),
        "duplicate": bool(matches),
    }
