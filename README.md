# ModMaster · 原神 Mod 智能修复大师

<p align="center">
  <img src="assets/icon.png" width="132" alt="ModMaster 图标">
</p>

> 只需一个软件解决一切：把 mod 拖进来，自动修复 + 一键导入 + 一键扫描修复全部，防撕裂、防变绿。

本应用面向 **原神 7.2 + GIMI（3DMigoto）** 的 mod 管理：旧哈希自动映射、顶点/IB 结构修复（人物撕裂）、
INI 智能编辑（冲突/旧写法）、ORFix 材质修复（人物变绿）全部自动完成，并附带启用/禁用、备份回滚、
INI 可视化编辑、删除不用的 Mod（移入回收站可恢复）、角色查重（一个角色一份 Mod）、多版本包合并与切换版本、游戏内切换按键说明、生效检测、启动游戏与 F10 重载。

![主界面](assets/screenshots/main.png)

<p align="center">
  <img src="assets/screenshots/duplicates.png" width="49%" alt="角色查重页签">
  <img src="assets/screenshots/effective.png" width="49%" alt="生效检测页签">
</p>

---

## 一、下载与安装

1. **获取代码**：`git clone https://github.com/lazofvwupb-crypto/ModMaster.git`，或在 [Releases](https://github.com/lazofvwupb-crypto/ModMaster/releases) 下载最新的 `ModMaster-v1.1.12.zip` 解压（旧版本在 Releases 历史里）。
2. **环境**：Windows 10/11 + Python 3.11（自带 tkinter）。默认游戏路径按 `D:\GenshinPS\...` 约定，可在 `modmaster/config.py` 或环境变量中修改（见下方 FAQ）。
3. **可选依赖**：`pip install -r requirements.txt`（`tkinterdnd2` 启用拖拽；`psutil` 作进程检测兜底）。不装也能运行，拖拽不可用时用按钮选择文件。
4. **启动**：双击 `启动Mod大师.bat`，或命令行 `pythonw app.py`。

> 说明：本仓库不包含任何游戏本体、Mod 文件或游戏资源；`vendor\` 下为离线修复引擎/映射数据副本（见文末说明）。

---

## 二、怎么用（3 步）

1. **打开**：双击桌面「ModMaster 原神Mod智能修复」或 `启动Mod大师.bat`。
2. **导入 / 修复**：
   - 把 mod 压缩包（zip）、文件夹、或 `.ini` **直接拖进窗口**；或点左侧「📦 选择 mod 文件 / 📁 选择文件夹」。
   - 已安装的 mod：点左侧「⚡ 一键扫描并修复全部」或选中某个 Mod 点「🔧 修复此 Mod」。
3. **进游戏**：切回游戏按 **F10** 重载（或点右上角「🔄 F10 重载」；没开游戏就点「🚀 启动游戏」）。

> 推荐流程：先「🔍 一键扫描全部」看问题清单 → 再「⚡ 一键扫描并修复全部」→ 切回游戏 F10。

---

## 三、功能清单

| 功能 | 说明 |
|---|---|
| 一键扫描并修复全部 | 按 哈希 → 撕裂结构 → INI 智能编辑 → ORFix 顺序处理 Mods 下全部 mod，自动备份、写报告 |
| 一键扫描全部 | 只读检查，列出每个 mod 的待修项与需注意项（不改文件） |
| 一键导入 | 拖拽/选择 zip、7z/rar（需系统有 7-Zip/WinRAR）、文件夹、.ini；自动解压、定位单模/多模、修复、安装到 `GIMI\Mods` |
| 多版本包（一个文件夹多个版本） | 同一 Mod 的多个版本（如 `ImmersiveTartaglia (v1) / (v2) / (v3) / (v4 - manual)`）同时导入时自动合并为**一个 Mod 文件夹**（各版本放子目录），只启用其中一个（优先 `manual` / 手动 版），不会因为多版同时启用互相覆盖而撕裂；选中后点**「🔀 切换版本」**选择要启用的版本（只停用其它版本，不删除文件），切回游戏按 F10 重载 |
| 游戏内切换按键说明 | 支持在游戏里按键切换形态 / 样式的 Mod 会读取 INI 的 `[Key...]` 节：选中后点**「⌨ 按键说明」**列出每个按键及其功能与生效条件（如 **「→ / ←」切换形态：Tartaglia → TartagliaDelusion → …**、**「5」切换 Shader 常亮：关 → 开**、**「Q」触发爆发 / 技能特效**、**「↓ / ↑」切换贴图样式：共 6 档**）；详情区也直接显示当前启用版本的按键；「🔀 切换版本」弹窗里每个版本下方标出该版本的按键（不同版本按键可能不同）；纯只读，不修改 INI |
| 同名 mod 处理 | 弹窗选择：覆盖旧版（旧版移入 `Mods\_backups`）/ 保留两个（自动改名）/ 跳过 |
| 角色查重（一个角色一份 Mod） | 按文件夹名 + INI/文件名内容识别每个 Mod 的角色/模型；列出同角色重复组，冲突组（同时启用 ≥2 份）标 ⚠ 并在主列表标「⚠同角色」；可在「🧬 角色查重」页签选中后点**「🔁 切换到此」一键切换**（启用所选、禁用同组其它启用项，不删除文件、可随时切回），也可单独**禁用/启用**或**删除所选**（删除 = 整个 Mod 移入 `Mods\_backups\deleted_<名字>_<时间>\`，可恢复）。识别规则（v1.1.11）：**手动标记**（查重页选中 Mod 点「🏷 标记角色」，写入 `.modmaster_state.json` 的 `char_override`，不改 Mod 文件；可随时清除恢复自动识别）优先；其次**模型哈希指纹**（内置角色哈希库，老哈希先经 GIFix 映射链推到 7.2，命中即高置信度）；再是文件夹名 / 内容别名。隐藏文件（如 `.nahidamd`、`.modmaster_state.json`）不计入证据；文本里只出现 1 处角色名不算识别；同角色分组只在双方都是高置信度（文件夹名 / 哈希命中，或内容 ≥3 处）时成立；词典已补齐经典角色与 6.x–7.x 新角色（优菈 / 枫原万叶 / 迪奥娜 / 罗莎莉亚 / 辛焱 / 烟绯 / 瑶瑶 / 米卡 / 埃洛伊 / 赛索斯 / 瓦蕾莎 / 伊涅芙 / 菈乌玛 / 法尔伽 / 尼可 / 爱丽丝 / 奈芙尔 / 杜林 Durin / 奥黛塔 Odette / 薇斯纳 Vesna / 菲林斯 Flins / 爱诺 Aino / 赫丽娅 Helia / 莉奈娅 Linnea 等） |
| 导入查重弹窗 | 导入的 Mod 与已安装 Mod 同角色/同模型时，弹窗列出现有 Mod（默认勾选），选择：**⏸ 禁用勾选的旧 Mod，并导入新 Mod（不删除、可随时切回）** / **🗑 删除勾选的旧 Mod，并导入新 Mod（移入 `_backups`）** / **📥 暂不导入（保留现有）** / **➕ 仍然导入（两份都保留）**；多模压缩包会整体先拦下，不安装任何一个 |
| 生效检测 | 「✅ 生效检测」页签读取 GIMI 的 `d3d11_log.txt`，逐 Mod 判断：✅ 生效 / ❌ 未加载 / ⏳ 待重启验证（启动后改过 INI）/ ⏸ 已禁用 / — 无日志；显示日志会话时间与加载依据 |
| 智能哈希修复 | 4.1 / 4.3 / 4.4–4.7 / 5.4 / 7.2 旧哈希 → 7.2 映射；4.1 角色同步重映射 Blend 顶点组（合并包/多版本子目录里的 blend 也会递归查找）；`old_draw_vb` 冲突处理 |
| 撕裂修复（结构） | 补全 `VertexLimitRaise` 的 `override_vertex_count` / `override_byte_stride`；检查 Position/Blend/Texcoord/IB 缺失、stride 与顶点数一致性、`draw` 超顶点上限、`handling = skip` 缺失等 |
| 顶点上限扩容（大 Mod 撕裂 / 缺件） | GIMI 自带 3DMigoto 1.3.16 的 `VertexLimitRaise` 上限只有 8.8MB（220,000 顶点 × 40 字节），顶点数超过 220,000 的 Mod（如 298,161 顶点的 Odette）会整块部件消失、跨上限三角形被拉到原点 →「向中心放射状撕裂」；扫描时提示 ⚠，修复时自动把 `GIMI\d3d11.dll` 上限扩容到 15.2MB（380,000 顶点，先备份 `d3d11.dll.bak-orig-8800000`），也可在「更多工具 → 🩹 顶点上限扩容」手动扩容 / 恢复原版 |
| INI 智能编辑 | 同一 mod 多个活动 INI 抢同一模型 hash → 保留主 INI、其余改名加 `DISABLED` 前缀并备份；旧槽位/新槽位缺少 `ORFix`/`NNFix` 调用时**逐分支**补上（多形态包每个分支各补一条，face 段不补、已由调用方补过的不重复补）；只把材质槽 `ps-t0..ps-t9` 当作绑定（`ps-t69` TexFx 等效应槽不算），同一绑定组重复的 `ORFix`/`NNFix` 自动清成一条（`ORFIX-DUP`）；检测旧 AGMG / ShaderRegex 写法、重复 section 等 |
| 防变绿（ORFix） | 规范化旧版贴图绑定到 7.2 约定（`ps-t0`=NormalMap、`ps-t1`=Diffuse、`ps-t2`=LightMap）；旧版无 NormalMap 槽位（`ps-t0`=Diffuse、`ps-t1`=LightMap）自动补 `run = CommandList\global\ORFix\NNFix`（新槽位补 `ORFix`）；调用内置 ORFix 引擎修复材质；缺法线时生成合法平法线 DDS |
| 启用 / 禁用 | 选中 Mod 一键禁用（活动 INI 改名加前缀并记录）或启用；不影响回滚 |
| 删除 Mod（主列表） | 选中不用的 Mod 点操作条「🗑 删除」（或按 Delete 键）→ 弹出确认 → 整个 Mod 目录移入 `Mods\_backups\deleted_<名字>_<时间>\`（文件保留可手动恢复）；删除后刷新列表、清理缓存并提示 F10 重载 |
| 回滚 / 撤销导入 | 单个 Mod「↩ 回滚 / 撤销导入」：修复过的 Mod 还原文件并移除修复时新建的平法线等；导入的 Mod 则撤销导入——整个 Mod 移入 `Mods\_backups`（不删文件），导入时覆盖的旧版本自动恢复；「↩ 备份与回滚」查看全部历史备份 |
| INI 编辑器 | 可视化编辑 mod 的 INI，保存前自动备份，可恢复最近备份 |
| 报告 | 每次修复/导入生成 Markdown + JSON 报告（`reports\` 目录），含前后对比、每项修复的规则/说明/文件 |
| 启动与重载 | 一键启动 GIMI Loader + 原神；F10 向游戏窗口发送重载；顶栏显示游戏运行状态 |

---

## 四、智能修复原理（为什么不会再撕裂 / 变绿）

修复按以下顺序执行，每一步都先备份再改、并记录报告：

1. **哈希（`hashfix.py`）**
   - 内置 4.1–7.2 的旧→新哈希映射表（基于 ModFixer/GIFix 数据），把旧 mod 的 `hash =` 全部替换为 7.2 新哈希；
   - 4.1 时代角色额外重映射 Blender/Blend 顶点组（按 GIFix 角色表，如 Ningguang Base / Amber Global）：编译时触发条件 = INI 里出现 4.4 时代 remap 键或其 4.1 旧哈希；blend 缓冲在 Mod 目录内递归查找（兼容 merged.ini 在包根、blend 在版本子目录的合并包），7.2 时代原生 Mod 不触发、不会二次映射；处理 `draw_vb` 与新哈希撞车；
   - 已映射过的 7.2 新哈希原样保留，不重复修改（幂等）。
   - 不认识的旧哈希会标 ⚠️ 警告，不会瞎改。
2. **撕裂结构（`structure.py`）**
   - 根据 Position/Blend buffer 文件大小与 stride 计算顶点数，补齐 `[TextureOverride*VertexLimitRaise]` 中的 `override_vertex_count`、`override_byte_stride`；
   - 检查缓冲/IB 文件缺失、stride 与文件大小不整除、`draw > 26779` 却无 VLR、IB `handling = skip` 缺失、`vb0/vb1/ib` 引用未定义资源等，能补的自动补，不能补的标警告并给中文建议；
   - 这是"人物撕裂 / 变成一团线"的首要原因。
   - **GIMI 旧加载器顶点上限**（`gimipatch.py`）：GIMI 自带 3DMigoto 1.3.16 只认旧的 `VertexLimitRaise` 段，把蒙皮缓冲放大到 8.8MB（220,000 顶点）；XXMI v1.8+ 生成的 Mod 用 `override_vertex_count` / `override_byte_stride` 精确声明顶点数（如 Odette 298,161 顶点、需 11.9MB），旧 DLL 不认 → 顶点号 ≥ 220,000 的头饰 / 裙摆 / 飘带 / 鞋整块消失、跨 220,000 的三角形被拉到原点 →「向中心放射状撕裂」。v1.1.9 起扫描会提示 `GIMI-VTX-LIMIT`，修复时自动把 `d3d11.dll` 的常量 8,800,000 → 15,200,000（380,000 顶点，先备份 `d3d11.dll.bak-orig-8800000`）并记为 `GIMI-VTX-PATCH`，等价于换 XXMI 的新版 DLL；「更多工具 → 🩹 顶点上限扩容」可手动扩容 / 恢复原版；
3. **INI 智能编辑（`inifixes.py`）**
   - 扫描一个 mod 内所有 `.ini`：同一模型 hash 被多个活动 INI 同时覆盖 → 只保留主 INI（优先合并/主命名的），其余改名为 `DISABLED_*.ini`（可一键回滚/启用），避免 GIMI 加载顺序不确定导致模型互相覆盖撕裂；
   - 规范化贴图槽位（防变绿关键：`ps-t0` 法线、`ps-t1` 漫反射、`ps-t2` 光照图），迁移旧槽位写法；
   - **自动补 ORFix / NNFix 调用**（6.1+ 贴图槽位变更的防变绿关键）：旧版槽位（`ps-t0`=Diffuse、`ps-t1`=LightMap，含 4 槽带 MetalMap/ShadowRamp）→ 补 `run = CommandList\global\ORFix\NNFix`；新版槽位（`ps-t0`=NormalMap、`ps-t1`=Diffuse）→ 补 `run = CommandList\global\ORFix\ORFix`；
     - `face` 段（`*Face*`）**绝不补**（官方说明：给脸加 ORFix 会变白脸）；
     - 已被 `TextureOverride` 等调用方补过（`run = CommandListXxx` + `run = ...\ORFix|NNFix`）的 `CommandList` 不重复补——ORFix 的引用槽位按当前绑定读取，连调两次会把 Diffuse / LightMap 再对调回去；
     - **多分支（`if $swapvar == N` 多形态）逐分支补全**：纯绑定分支补在最后一条 `ps-t` 之后；分支内自行 `draw` 或调用其它 CommandList（如 `run = CustomShaderTransparency`）的，在该动作之前就地补，并删除 `endif` 之后多余的总 `ORFix` 尾巴（否则会二次调用把槽位对调回去）；分支只绑定、由 IB 覆盖出图且尾巴在 `endif` 之后（可莉 / fnn 型）保持不动；
     - 旧式内联覆盖（`ps-t0`=Diffuse、`ps-t1`=LightMap、只 `ib` 绑定不自行绘制、且未调用其它 CommandList，如公子水刃 / 水枪）也补 `NNFix`；带外部 `run = CommandList\TexFx\...` 等效应节不碰；
     - **只把材质槽 `ps-t0..ps-t9` 当作绑定**：`ps-t69`（TexFx）/ `ps-t70`（outline）等效应槽位不算——否则像 `ps-t1=Diffuse; run ORFix; ps-t69=TexFx; run TexFx; draw` 这样已有 ORFix 的段落会被误判成缺少 ORFix 又补一条（v1.1.8）；
     - **重复调用清理（`ORFIX-DUP`）**：同一绑定组里连续两次 `ORFix`/`NNFix`（被重复补过、或模板本身写重）→ 移除多余那条、保留第一条；嵌套 `if` 分支各自带 ORFix 不算重复（v1.1.8）；
     - 找不到 `BufferValues\ORFix.ini` 全局库时只给警告，不瞎补；
   - 检测 `ShaderRegex`/旧 `AGMG` 着色器覆盖、重复 section 等，能自动改的改，其余标警告。
4. **ORFix / 变绿（`orfix_bridge.py`）**
   - 调用内置 ORFix Repair V5.1.2 引擎 `preview` 预览 → 备份后 `normal` 实际修复；ORFix 生成的 `ORFixRepair_*` 报告与自带 `.bak` 统一收进 `backups\<名字>_<时间>\_orfix_meta\`，`Mods` 目录保持干净（预览产物直接清理）；
   - 若 ORFix 不适用（如无历史版本记录）但模型缺法线贴图，自动生成最小合法平法线 DDS（4x4 未压缩 DDS，平坦法线），避免材质发绿；
   - 全程失败不阻塞，最多给出警告。

最终效果：单模 / 多模导入后自动走完以上四步，安装进 `GIMI\Mods`，切回游戏 F10 即可；若仍异常，
报告里会明确写 ⚠️ 需注意项（例如哈希不在映射表、极端旧模型需换 7.2 版）。

---

## 五、安全、备份与回滚

- 所有修改前把将被改的文件复制到 `backups\<名字>_<时间>\`（含 `manifest.json`，记录改动/新建文件；ORFix 审计产物在 `_orfix_meta\`）；
- 覆盖安装时旧 mod 目录移入 `GIMI\Mods\_backups\`；
- 回滚（修复过的 Mod）= 还原备份文件 + 删除修复时新建的文件（平法线等）；回滚（导入的 Mod）= 撤销导入：整个 Mod 移入 `GIMI\Mods\_backups\`（不会删除文件），若导入时覆盖了旧版本会同时恢复旧版本；每次导入/修复都会写回滚清单，即使 0 修复也能撤销导入；
- 修复后再回滚的优先级：以该 Mod 最近一次操作为准（先回滚修复，再回滚导入）；
- 删除（主列表「🗑 删除」或 Delete 键）= 把整个 Mod 目录移入 `Mods\_backups\deleted_<名字>_<时间>\` 回收站，不真正删文件；想恢复把目录移回 `Mods` 即可；
- 禁用（「⏸ 禁用 / 启用」、导入查重弹窗的「禁用旧 Mod 并导入新的」、查重页签的「🔁 切换到此」）= 只给活动 INI 加 `DISABLED` 前缀并记录清单，**不移动、不删除任何 Mod 文件**；同角色多份 Mod 可以都留在 `Mods` 里，用「🔁 切换到此」或「⏸ 禁用 / 启用」来回切换，切换后 F10 重载即可生效；
- 多版本包（一个文件夹内多个版本子目录，如 `ImmersiveTartaglia\{v1, v2, v3, v4 - manual}`）的**「🔀 切换版本」**同上：只启用所选版本、禁用其余版本，不删除文件；同时启用多个版本会互相覆盖同一个模型哈希，游戏内表现为撕裂 / 错乱；
- **「⌨ 按键说明」**只读取 INI 展示按键与功能，不修改任何文件；「🔀 切换版本」弹窗里每个版本下方也会标出该版本自己的按键；
- 每次修复/导入写报告到 `reports\`（Markdown + JSON）；
- 导入文件夹源时先复制到 `work\` 再修，**不会改动你的原始文件夹**；
- 不修改系统配置、不联网（ORFix 离线引擎内置）。

---

## 六、目录结构

```
D:\GenshinPS\ModMaster\
├─ app.py                  # 桌面应用入口（tkinter）
├─ 启动Mod大师.bat          # 双击启动（pythonw 无控制台）
├─ assets\                 # 应用图标（icon.ico / icon.png）与界面截图
├─ modmaster\
│  ├─ config.py            # 路径与设置
│  ├─ models.py            # Action / ImportResult 数据模型
│  ├─ fsutil.py            # 读写、备份、还原
│  ├─ inifile.py           # INI 解析/写回
│  ├─ scanner.py           # mod 发现、活动/禁用 INI 遍历
│  ├─ pipeline.py          # 修复流水线、导入、回滚、报告
│  ├─ hashfix.py           # 哈希修复（7.2 映射）
│  ├─ structure.py         # 撕裂/顶点/资源结构修复
│  ├─ gimipatch.py         # GIMI 加载器顶点上限（8.8MB→15.2MB）检测 / 扩容 / 恢复
│  ├─ inifixes.py          # INI 智能编辑/冲突/槽位
│  ├─ orfix_bridge.py      # ORFix 材质修复桥 + 平法线
│  ├─ importer.py          # 解压 / 多模定位 / 安装 / 冲突
│  ├─ game.py              # 启动游戏 / F10 重载 / 状态
│  ├─ chars.py             # 角色识别 / 同角色·同模型查重
│  ├─ effective.py         # 生效检测（解析 d3d11_log.txt）
│  └─ dnd.py               # 拖拽支持（tkinterdnd2 可选）
├─ vendor\gifix\           # GIFixVersion72.py（7.2 映射数据源）
├─ vendor\orfix\           # ORFix Repair V5.1.2 引擎副本
├─ tests\                  # 各模块单测 + 真实样本端到端验证
├─ backups\  work\  reports\   # 运行期生成，已 .gitignore
```

---

## 七、命令行自测

```powershell
$py = 'python'   # 或你本机的 Python 3.11 解释器
# 全部单测（85 项；都在临时目录运行，不碰真实 GIMI\Mods）
& $py -m unittest discover -s tests -p 'test_*.py'
# 真实样本端到端（需要把测试 mod zip 放到 D:\GenshinPS\mods-inbox 并改 verify_samples.py 里的 INBOX）
& $py tests\verify_samples.py
```

---

## 八、已知限制 / FAQ

- **7z/rar**：本机没装 7-Zip/WinRAR 时会提示失败，请转成 zip 或解压后拖文件夹。
- **极旧模型**：4.1 之前、哈希不在映射表里的角色/模组，工具不会乱改，会标 ⚠️；建议换 7.2 版。
- **4.1 老 Mod 人物撕裂（顶点组未重映射）**：4.1 时代老 Mod 的顶点组编号与 7.2 不同（如宁光 Ningguang Base、安柏 Amber Global、莫娜、迪卢克、刻晴、温迪、芭芭拉等），只换哈希不重映射 Blend 顶点组会导致骨骼拉错顶点 → 撕裂。若 Mod 是合并包（`merged.ini` 在包根、`*Blend.buf` 在 `no skirt\` / `skirt\` 等版本子目录），旧版只在 INI 同目录找 blend 会漏掉（报告提示「缺少 blend .buf」）。v1.1.7 起会递归整个 Mod 目录查找并重映射（报告写「已重映射 4.1 顶点组（角色名）：N 个 blend 文件」）；之前装过的老 Mod 若报告里有过该 ⚠️，重跑一次「修复此 Mod」/「一键扫描并修复全部」即可补上（幂等，已处理过的 blend 会记录在 `.modmaster_state.json` 不重复映射）。7.2 时代原生 Mod 只有 7.2 新哈希，不会触发重映射。
- **整身发黄**：`ORFix` / `NNFix` 被连续调用了两次——常见于带 TexFx 的 Mod（`ps-t69` 之后还多出一条 `run = CommandList\global\ORFix\ORFix`），第二次会把已重排的槽位再当新布局读一遍。v1.1.8 起 ORFix 规则只认材质槽 `ps-t0..ps-t9`，已有 ORFix 不再重复补；已有多余调用的 Mod 重跑「修复此 Mod」/「一键扫描并修复全部」即会以 `ORFIX-DUP` 清成一条（已修好木偶 `Sandrone`）。
- **大 Mod 缺件 / 向中心放射状撕裂（GIMI 顶点上限 8.8MB）**：GIMI 自带的 3DMigoto 1.3.16 只认旧的 `VertexLimitRaise`，蒙皮缓冲上限 8.8MB（220,000 顶点 × 40 字节）；顶点数超过 220,000 的 Mod（如 Odette 298,161 顶点）会：头饰 / 裙摆 / 飘带 / 鞋等整块部件消失，手腕 / 脚尖 / 脚后跟等处被拉成「向中心放射状」的尖刺（跨越 220,000 顶点的三角形被拉到原点）。v1.1.9 起扫描会标 `GIMI-VTX-LIMIT`，修复时会自动把 `GIMI\d3d11.dll` 的常量 8,800,000 → 15,200,000（380,000 顶点，先备份 `d3d11.dll.bak-orig-8800000`）并写 `GIMI-VTX-PATCH`；也可在「更多工具 → 🩹 顶点上限扩容」手动扩容 / 恢复，或改用 XXMI Launcher 自带的新版 DLL（原生支持 `override_vertex_count`，无需扩容）。
- **变绿**：确认已 F10 重载、mod 已启用；本工具会自动给旧贴图槽位补 `ORFix` / `NNFix` 调用（6.1+ 贴图槽位变更后最常见原因）；若多形态包切换时个别形态发绿（有的是绿的、有的正常），是该形态所在分支没补到 ORFix——重跑一次「修复此 Mod」/「一键扫描并修复全部」即可逐分支补全（v1.1.6+，幂等）；若报告提示残留旧 ShaderRegex/AGMG 覆盖，需手动删掉对应旧 shader 配置；旧模型没有 7.2 版时仍可能无法完全修好。
- **角色被认错 / 不同角色被判成同一个人**：v1.1.10 修复——角色查重此前把 Mod 目录里的隐藏标记文件（分享站写入的 `.nahidamd`，多个无关 Mod 都有）也当成识别证据，里面的 `nahid` 片段让它被认成「纳西妲」，于是爱诺 / 赫丽娅 / 莉奈娅 / 杜林等 Mod 全被并进同一个「纳西妲」重复组。现在隐藏文件不计入证据、只有 1 处弱提及不指定角色、同角色分组要求双方都是高置信度（文件夹名命中或内容 ≥3 处）；同时补上了 6.x–7.x 新角色（杜林、奥黛塔、薇斯纳、菲林斯、爱诺、赫丽娅、莉奈娅）与 `yaeHair`（八重神子）的别名。升级后到「🧬 角色查重」点「🔄 刷新」即可看到正确识别结果。若仍有个别 Mod 认不准（比如名字不含角色名、又没有可识别的哈希），v1.1.11 起可在查重页选中它点**「🏷 标记角色」**手动指定（写入 Mod 目录的 `.modmaster_state.json`，不影响 Mod 文件，可随时清除）；v1.1.11 还加入了**模型哈希指纹**识别（内置角色哈希库，老哈希自动走 GIFix 映射链推进 7.2，命中即高置信度，如宁光 `4c2f9a0a` / `e4fc5902`、奥黛塔 `6e92bf69` 等）并补齐了经典角色与新角色的别名。
- **多 mod 抢同一角色**：主列表会标「⚠同角色」，到「🧬 角色查重」页签选中想用的那份点「🔁 切换到此」即可一键切换（旧 Mod 只禁用不删除、文件都保留，可随时切回），也可禁用或删除多余的那份；导入同角色 Mod 时也会弹窗让你选择 禁用旧版并导入新版 / 删除旧版 / 暂不导入 / 仍然导入。
- **多版本包被同时启用（撕裂/错乱）**：同一个 Mod 的 v1 / v2 / v3 / v4 等版本覆盖相同模型哈希，同时启用会重复绘制、互相覆盖，游戏内就是撕裂或错位——只启用一个版本即可。新版导入多版本包时会自动合并为一个文件夹并只启用默认版本（优先 manual）；已经分开成多个文件夹的，选中后逐个「⏸ 禁用」只留一个，或先合并再「🔀 切换版本」。
- **不知道游戏里按什么键切换形态**：选中该 Mod 点「⌨ 按键说明」（或看右侧详情区的「⌨ 游戏内按键」），会列出每个按键和功能；按键只对该角色生效，带「仅当」条件的需在对应状态（如该角色出战、潜水 / 陆地）才生效；按键切换即时生效，不需要按 F10；没有 `[Key...]` 节的自变形态 Mod（如靠技能自动切换的版本）不显示按键。
- **「一键修复」卡住不动（CPU 100%、进度停住）**：v1.1.12 修复——报告文件名原先用 `with_suffix(".md")`，Mod 名带点（如 `Xianyun ChenyuVale v1.2`、`Mod 1.0`）时 `.2_<时间戳>` 被当后缀替换，报告名塌成 `修复_Xianyun ChenyuVale v1.md`；若这个塌名文件已存在（上一次同样的 Mod 就会留下），重名计数循环判定名永远不变 → 死循环卡死。升级到 v1.1.12 后重跑「一键扫描并修复全部」即可；`reports\` 里已有的塌名旧报告可以直接删掉，不影响新报告。
- **ORFix**：对没有历史备份记录的 mod 可能只给出少量修复项，这是引擎行为，不是失败。
- 路径可用环境变量覆盖：`MODMASTER_MODS_DIR`、`MODMASTER_GAME_DIR`、`MODMASTER_GIMI_DIR`、`MODMASTER_FPS_DIR`、`MODMASTER_LAUNCH_SCRIPT`。

---

## 九、版本

- v1.1.12（2026-12-17）：**修复「一键修复」卡死（CPU 100%、进度不再前进）**——报告文件名由 `base.with_suffix(".md")` 生成，而 Mod 名里带点（如 `Xianyun ChenyuVale v1.2`）时 `.2_<时间戳>` 被当成文件后缀整段替换，报告名塌成 `修复_Xianyun ChenyuVale v1.md`；一旦这个塌名文件已存在，重名计数循环 `while base.with_suffix(".md").exists()` 的判定文件名永远不变 → 死循环把 CPU 打满、一键修复停在该 Mod 不动（前一次修复留下的正是这个塌名文件，所以第二次必然卡住）。现改为按整串加 `.md` / `.json` 并保留原文点号，另加 999 次兜底；已有塌名旧报告不影响新报告（不再被覆盖）。新增 2 项 `test_pipeline` 回归测试（180 项全过）。
- v1.1.11（2026-12-17）：**角色识别/查重准确率大幅提升**——新增①**手动标记**（「🧬 角色查重」页选中 Mod 点「🏷 标记角色」→ 下拉选角色 → 写入 `.modmaster_state.json` 的 `char_override`，优先于自动识别，可清除恢复；「生效检测」也按此标记角色）；②**模型哈希指纹**（内置 `character_database.json` 角色哈希库 495 条/82 角色 + GIFix 旧哈希映射链，老 Mod 哈希也能命中，命中即高置信度）；③**词典补齐**（优菈 / 枫原万叶 / 迪奥娜 / 罗莎莉亚 / 辛焱 / 烟绯 / 瑶瑶 / 米卡 / 埃洛伊 / 赛索斯 / 瓦蕾莎 / 伊涅芙 / 菈乌玛 / 法尔伽 / 尼可 / 爱丽丝 / 奈芙尔等 30+ 别名）。新增 10 项 `test_chars` 测试（178 项全过）。
- v1.1.10（2026-12-17）：**修复角色识别 / 查重误判（不同角色被当成同一个人）**——角色证据收集此前把隐藏标记文件 `.nahidamd`（分享站写入，多个无关 Mod 都有）算进证据，其中的 `nahid` 片段命中「纳西妲」，导致爱诺 / 赫丽娅 / 莉奈娅 / 两个杜林等 5 个无关 Mod 被并进「纳西妲」重复组并报冲突；现隐藏文件 / 隐藏目录不计入证据、1 处弱提及不指定角色（`low`）、同角色分组只在双方都是高置信度（名称命中或内容 ≥3 处）时成立，另补上 6.x–7.x 新角色（杜林 Durin / 奥黛塔 Odette / 薇斯纳 Vesna / 菲林斯 Flins / 爱诺 Aino / 赫丽娅 Helia / 莉奈娅 Linnea）与 `yae` 别名；新增 11 项 `test_chars` 测试（168 项全过）。
- v1.1.9（2026-12-16）：**修复大 Mod 缺件 / 向中心放射状撕裂（GIMI 旧加载器顶点上限 8.8MB）**——GIMI 自带 3DMigoto 1.3.16 只认旧的 `VertexLimitRaise`，蒙皮缓冲上限 8.8MB = 220,000 顶点 × 40 字节；XXMI v1.8+ 生成的 Mod 用 `override_vertex_count` 声明顶点数（如 Odette 298,161 顶点、需 11.9MB），旧 DLL 不认 → 顶点号 ≥ 220,000 的头饰 / 裙摆 / 飘带 / 鞋整块消失、跨上限的三角形被拉到原点 →「向中心放射状撕裂」。新增 `gimipatch.py`：扫描时检测超 220,000 顶点的 Mod 并警告（`GIMI-VTX-LIMIT`）；修复时自动把 `GIMI\d3d11.dll` 的 VertexLimitRaise 常量 8,800,000 → 15,200,000（380,000 顶点，先备份 `d3d11.dll.bak-orig-8800000`，`GIMI-VTX-PATCH`）；「更多工具 → 🩹 顶点上限扩容」可查看状态 / 手动扩容 / 恢复原版；已用此修复 Odette Lolita Mod；新增 15 项 `test_gimipatch` 测试（156 项全过）。
- v1.1.8（2026-12-16）：**修复木偶全身发黄（ORFix 被重复调用）**——多分支 ORFix 规则此前把 `ps-t69`（TexFx）也当成材质槽，导致本来已有一条 `ORFix` 的 `TextureOverrideSandroneA`（`ps-t1=Diffuse; run ORFix; ps-t69=TexFx; run TexFx; draw`）被误判为缺少 ORFix、又多补了一条，两次调用把已重排的槽位再当新布局读一遍 → 整身发黄；现只把材质槽 `ps-t0..ps-t9` 当作绑定，并新增 `ORFIX-DUP`：同一绑定组里重复的 `ORFix`/`NNFix` 自动清成一条（保留第一条，嵌套分支不算重复）；已修复 `Sandrone`（移除多余 ORFix，与源文件一致）；新增 4 项 `test_inifixes` 测试（141 项全过）。
- v1.1.7（2026-12-16）：**修复 4.1 老 Mod 合并包撕裂（顶点组未重映射）**——`hashfix` 的 4.1 顶点组重映射此前只在 INI 同目录找 `*blend*.buf`，合并包（`merged.ini` 在包根、blend 在 `no skirt\` / `skirt\` 等版本子目录）会漏掉并提示「缺少 blend .buf」，导致 4.1 老 Mod 撕裂；现在递归整个 Mod 目录查找并重映射，且触发条件改为 GIFix 同款「4.4 时代 remap 键 或 4.1 旧哈希」（7.2 原生 Mod 不再可能被误映射）；已修复新导入的 `Ningguang ishtar`（宁光，`no skirt` / `skirt` 两份 `NingguangBlend.buf` 按 Ningguang Base 表重映射）；新增 13 项 `test_hashfix` 测试。
- v1.1.6（2026-12-16）：**多分支 ORFix 补全**——多形态 Mod（`if $swapvar == N` 多分支）逐分支补 `ORFix` / `NNFix`（纯绑定分支补在最后一条 `ps-t` 之后；分支内 `draw` / 调用其它 CommandList 的补在动作之前），并清理多余的顶层尾巴，修复「切换形态时有的发绿、有的正常」；已修复新导入的纳西妲多形态包（`新建文件夹 (10)` 的 Head / Body / Extra / BB 共 63 处分支）与公子的水刃 / 水枪旧槽位（`ImmersiveTartaglia` 补 `NNFix`）。
- v1.1.5（2026-12-16）：新增**游戏内切换按键说明**——选中支持按键切换的 Mod 点 **「⌨ 按键说明」**（或看详情区「⌨ 游戏内按键」），列出每个按键及其功能与生效条件（按键、循环 / 开关 / 触发类型、作用变量与各取值含义、条件），如「→ / ← 切换形态：Tartaglia → …」「5 切换 Shader 常亮」「Q 触发爆发」；「🔀 切换版本」弹窗里每个版本下方标出该版本的按键；纯只读展示。
- v1.1.4（2026-12-16）：**多版本包合并与切换**——同一 Mod 的多个版本（括注 v1 / v2 / v3 / v4 - manual 等）导入时自动合并为一个 Mod 文件夹（各版本子目录），只启用默认版本（优先 manual / 手动），不再出现「导入一个包变 4 个文件夹、4 版同时启用导致游戏内撕裂」；主列表新增 **「🔀 切换版本」** 弹窗切换版本（不删除文件）；修正导入暂存阶段找不到 ORFix 全局库的误报；修复 INI 切换偶发被占用失败（自动重试）。
- v1.1.3（2026-12-16）：导入查重弹窗新增 **「⏸ 禁用勾选的旧 Mod，并导入新 Mod」**（旧 Mod 文件保留、只停用，玩家无需删除即可切换）；「🧬 角色查重」页签新增 **「🔁 切换到此」** 一键切换同角色 Mod（启用所选、禁用同组其它启用项，不删除任何文件，可随时切回）。
- v1.1.2（2026-12-16）：主列表操作条新增 **删除**——选中不用的 Mod 点「🗑 删除」或按 Delete 键，确认后整个 Mod 移入 `Mods\_backups\deleted_<名字>_<时间>`（文件保留可手动恢复）。
- v1.1.1（2026-12-16）：修复**旧贴图槽位 Mod 变绿**——INI 智能编辑新增自动补 `ORFix` / `NNFix` 调用（旧 2/3/4 槽 → `NNFix`，新 3 槽 → `ORFix`；face 段不补、不重复补）；已用新规则修复 `可莉`、`fnn`、`流浪者性转`、`新建文件夹 (8)`（公子/娜维娅）的同类问题。
- v1.1.0（2026-12-15）：新增**角色查重 / 一个角色一份 Mod**（导入查重弹窗：删除旧版 / 暂不导入 / 仍导入；查重页签一键禁用或删除所选，删除移入 `_backups` 可恢复）与**生效检测**（读 `d3d11_log.txt` 判断是否生效、待重启验证）；启用新图标（窗口/任务栏/桌面快捷方式/标题栏），开源发布到 GitHub。
- v1.0.0（2026-12-15）：首个完整版（哈希 / 撕裂结构 / INI 智能编辑 / ORFix 变绿 / 平法线 / 拖拽与一键导入 / 一键扫描修复 / 启停 / 回滚 / INI 编辑器 / 报告 / 启动与 F10）。

---

## 说明与致谢

- 本项目为个人本地 Mod 管理工具，仅供学习与个人使用；请勿用于商业用途或传播游戏资源。
- `vendor\gifix\GIFixVersion72.py`（旧→新哈希映射数据）与 `vendor\orfix\`（ORFix Repair V5.1.2 引擎副本）来自本机已有工具，版权归各自原作者所有，随附仅用于离线运行；如不需要可删除对应目录（哈希/ORFix 相关功能会降级并给出提示）。
- 应用图标由项目作者使用 **Nano Banana Pro**（Google Gemini 图像模型）生成，设计主题为「金缮方块（Mended Block）」：深色圆角方块 + 金缮裂纹般的发光 Z。图标源文件与截图随仓库发布（`assets\`）。
