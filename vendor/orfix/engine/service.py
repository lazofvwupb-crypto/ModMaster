"""Unified repair plan, independent of Qt; no runtime Go or subprocess."""
from dataclasses import dataclass,field
from pathlib import Path
import os
from .parser import Doc,Section,kv
from .diagnostics import Decision,write_reports
from .rules import material,complex,face,recipe
from .transaction import *
from . import identity
@dataclass
class Plan:
    path:Path;original:bytes;patched:bytes;records:list;companions:list=field(default_factory=list)
@dataclass
class Result:
    phase:str;scanned:int=0;modified:int=0;face_risks:list=field(default_factory=list);changes:list=field(default_factory=list);errors:list=field(default_factory=list);warnings:list=field(default_factory=list);log_path:str='';records:list=field(default_factory=list);entries:list=field(default_factory=list)

def hash_signature(path,data):
    """Ordered raw active hash declarations with their section context.

    Preserve values, formatting, duplicates, position relative to other hash
    declarations, and section ownership. No assumption about hash validity.
    """
    d=Doc(path,data); section=None; headers={s.start:s.name for s in d.sections}; result=[]
    for i,line in enumerate(d.lines):
        if i in headers:section=headers[i]
        k,v=kv(line)
        if k=='hash' or k.endswith('_hash') or k.endswith(' hash'):
            result.append((section,line))
    return tuple(result)

def hash_unchanged(path,before,after):
    return hash_signature(path,before)==hash_signature(path,after)

def _hash_guard(d,out,records):
    if hash_unchanged(d.path,d.data,out):return out,records
    for r in records:
        if r.decision in ('auto_repair','requires_confirmation'):
            r.decision='blocked';r.diff=[];r.reason+='；SAFE-004：Hash 只读保护拒绝候选'
    records.append(Decision('SAFE-004','file','blocked',reason='游戏资源 Hash 声明发生变化，禁止写入整个候选',file=str(d.path)))
    return d.data,records

def _guard_stage(d,out,records,db,facemode=False):
    out,records=_hash_guard(d,out,records)
    if out==d.data:return out,records
    gate=identity.Identity(d,db)
    keys=identity.changed_sections(d,out)
    bad=[] if keys is not None else ['<structural change>']
    for k in keys or []:
        if k.startswith('resource'):
            # Legacy complex rule can remove a stray character in a resource declaration.
            # All references must be in confirmed eligible overrides/commands.
            import re
            ref=re.compile(r'(?<![A-Za-z0-9_.-])'+re.escape(k)+r'(?![A-Za-z0-9_.-])',re.I)
            owners=[s.key for s in d.sections if s.key!=k and any(ref.search(l) for _,l in d.active(s))]
            if owners and all(gate.eligible(o,facemode) for o in owners):continue
        elif gate.eligible(k,facemode):continue
        bad.append(k)
    if not bad:
        for r in records:
            if r.decision in ('auto_repair','requires_confirmation'):
                r.checks.append(f'SAFE-003 角色资格通过；数据库 revision={db.revision}')
        return out,records
    candidates=[r for r in records if r.decision in ('auto_repair','requires_confirmation')]
    # Ordinary rules report section-local candidates. Preserve unrelated eligible
    # edits when no cross-section resource declaration or face plan is involved.
    selective=(not facemode and keys is not None and bool(candidates)
               and all(k.startswith(('textureoverride','commandlist')) for k in keys)
               and all(r.section.lower() in keys for r in candidates))
    for r in candidates:
        if not selective or r.section.lower() in bad:
            r.decision='blocked';r.diff=[];r.reason+='；SAFE-003：角色身份未确认或相关候选不可安全拆分，撤销修改'
        else:r.checks.append(f'SAFE-003 角色资格通过；数据库 revision={db.revision}')
    for k in bad:
        sec=d.by.get(k);h=d.value(sec,'hash') if sec else ''
        reason='已知非角色资源，禁止普通修复' if db.noncharacter(h) else '无足够同一角色资源指纹，或共享/未知调用，禁止候选写入'
        records.append(Decision('SAFE-003',sec.name if sec else k,'blocked',checks=[f'数据库 revision={db.revision}',f'候选区块：{k}'],reason=reason,target_hash=h,file=str(d.path)))
    if not selective:return d.data,records
    new=Doc(d.path,out);lines=d.lines[:d.sections[0].start]
    for original,modified in zip(d.sections,new.sections):
        lines.extend(d.lines[original.start:original.end] if original.key in bad else new.lines[modified.start:modified.end])
    return '\n'.join(lines).encode('utf-8'),records

def _qualified_roots(d,db,face=False):
    gate=identity.Identity(d,db)
    return [s.key for s in d.sections if s.key.startswith('textureoverride') and gate.eligible(s.key,face)]

def _identity_skip(d,db,face=False):
    hashes=sorted({d.value(s,'hash').lower() for s in d.sections if s.key.startswith('textureoverride') and d.value(s,'hash')})
    nonchar=[h for h in hashes if db.noncharacter(h)]
    checks=[f'数据库 revision={db.revision}']
    if nonchar:checks.append('命中非角色/冲突资源：'+', '.join(nonchar[:24]))
    return Decision('SAFE-003','file','blocked',checks=checks,reason='无已确认的角色'+('面部' if face else '网格')+'资源；不进入修复规则',file=str(d.path))

def _material_plan(path,data,db):
    d=Doc(path,data);records=[];companions=[]
    if d.unsafe_global() or d.legacy():
        return Plan(path,data,data,[Decision('SAFE-001','file','blocked',reason='命名空间/重复区块/include/ShaderRegex 或历史 Reflection，保留原样',file=str(path))])
    # No historical Hash/Blend migration in the runtime repair pipeline.
    if not _qualified_roots(d,db):
        return Plan(path,data,data,records+[_identity_skip(d,db)])
    candidate,r,handled=recipe.recipe(d)
    out,r=_guard_stage(d,candidate,r,db);records+=r
    if not handled:
        for fn in (material.safe_texfx,material.basic,material.enhanced,complex.transform,lambda d:complex.transform(d,True)):
            current=Doc(path,out);candidate,r=fn(current);out,r=_guard_stage(current,candidate,r,db);records+=r
    # Intermediate rejected groups may be resolved by a later rule. Retain
    # evidence, but mark superseded rather than presenting stale final skips.
    applied={r.section.lower() for r in records if r.decision=='auto_repair' and r.rule_id in ('MAT-004','MAT-006')}
    for r in records:
        if r.decision=='needs_diagnosis' and r.section.lower() in applied:r.decision='superseded';r.reason+='；后续规则已生成候选修改（仍需实测）'
    final_doc=Doc(path,out)
    explained={r.section.lower() for r in records}
    for sec in final_doc.sections:
        if not sec.key.startswith('textureoverride') or sec.key in explained or 'face' in sec.key:continue
        bindings=material.bound(final_doc,sec)
        if not bindings:continue
        from .diagnostics import decision
        from .parser import FIX,code,outfit,classify
        if any(FIX.fullmatch(l) for _,l in final_doc.active(sec)):
            records.append(decision(final_doc,sec,'SAFE-001','no_change',['发现已有修复调用'],'不重复添加；需确认实际绘制路径及渲染状态'))
        else:
            kind,why=classify(final_doc,bindings)
            records.append(decision(final_doc,sec,'SAFE-001','needs_diagnosis',['已发现材质绑定'],why or ('角色网格关系/绘制路径不满足自动修复合同' if not outfit(final_doc,sec) else '未满足具体规则全部前提')))
    out,records=_hash_guard(d,out,records)
    return Plan(path,data,out,records,companions)

def material_plan(path,data,db=None):
    return _material_plan(path,data,identity.load_database() if db is None else db)

def _face_plan(path,data,db):
    d=Doc(path,data)
    if not _qualified_roots(d,db,True):
        return Plan(path,data,data,[_identity_skip(d,db,True)])
    out,records=face.analyze(d)
    out,records=_guard_stage(d,out,records,db,True)
    return Plan(path,data,out,records)

def face_plan(path,data,db=None):
    return _face_plan(path,data,identity.load_database() if db is None else db)

def files(root):
    for parent,dirs,names in os.walk(root,followlinks=False):
        dirs[:]=sorted(x for x in dirs if not Path(parent,x).is_symlink() and not x.lower().startswith('disabled'))
        for name in sorted(names):
            p=Path(parent,name)
            if p.suffix.lower()=='.ini' and not p.is_symlink() and not name.lower().startswith('disabled') and name.lower()!='orfix.ini':yield p

def scan(root,facemode=False,db=None):
    db=identity.load_database() if db is None else db
    plans=[];errors=[];scanned=0
    for p in files(root):
        scanned+=1
        try:
            if p.stat().st_size>8*1024*1024:raise ValueError('INI 大于 8 MiB')
            data=p.read_bytes()
            if b'\0' in data:raise ValueError('NUL 数据')
            plans.append((face_plan if facemode else material_plan)(p,data,db))
        except (UnicodeError,ValueError,OSError) as e:errors.append(f'{p}: {e}')
    return plans,scanned,errors

def env_warnings(root,plans):
    content=b'\n'.join(p.patched for p in plans).lower();out=[]
    ancestors=[root,*list(root.parents)[:4]]
    if b'commandlist\\global\\orfix\\' in content and not any((p/q).is_file() for p in ancestors for q in ('ORFix.ini','global/ORFix.ini','global/ORFix/ORFix.ini')) and not any(p.name.lower()=='orfix.ini' for p in root.rglob('*.ini')):out.append('未找到 ORFix 全局库（可能位于扫描范围外）')
    if b'commandlist\\texfx\\' in content and not any((p/q).is_file() for p in ancestors for q in ('TexFx/Main.ini','global/TexFx/Main.ini','TexFx.ini')):out.append('未找到 TexFx 全局库（可能位于扫描范围外）')
    return out

def run(folder,phase,prior=None):
    root=Path(folder).resolve();r=Result(phase);when=stamp()
    if not root.is_dir():r.errors.append('无效目录');return r
    if phase not in ('preview','normal','face','rollback'):raise ValueError('未知操作')
    if phase=='rollback':
        try:r.modified,r.changes=restore(root)
        except Exception as e:r.errors.append(str(e))
    else:
        db=identity.load_database()
        plans,r.scanned,r.errors=scan(root,phase=='face',db)
        r.records=[x for p in plans for x in p.records];r.warnings=env_warnings(root,plans)+[f'角色指纹库 revision={db.revision} SHA256={db.digest}',f'数据库更新状态：{identity.UPDATE_STATUS}']
        if phase in ('normal','face'):
            # Atomic per whole invocation; only INI material edits are permitted.
            edits=[];policy_failed=False
            for p in plans:
                if p.companions or p.path.suffix.lower()!='.ini' or not hash_unchanged(p.path,p.original,p.patched):
                    policy_failed=True
                    r.errors.append('SAFE-004：禁止 Hash 或非 INI 资源修改：'+str(p.path))
                    r.records.append(Decision('SAFE-004','file','blocked',reason='提交前发现 Hash 变化或非 INI 修改，整批取消',file=str(p.path)))
                elif p.patched!=p.original:edits.append((p.path,p.original,p.patched))
            if policy_failed:
                edits=[]
                for record in r.records:
                    if record.decision in ('auto_repair','requires_confirmation'):
                        record.decision='blocked';record.diff=[];record.reason+='；SAFE-004：整批提交取消'
            if edits:
                entries=[]
                try:
                    # Check stage continuity BEFORE changing files.
                    if phase=='face' and prior:
                        for p,a,b in edits:
                            old=next((x for x in prior if x['ini']==rel(root,p)),None)
                            if old and sha(a)!=old['patched_sha256']:raise ValueError('面部阶段前文件已被修改：'+str(p))
                    entries=commit(root,edits,when)
                    merged=merge(prior or [],entries) if phase=='face' else entries
                    manifest(root,merged,when);r.entries=merged;r.modified=len(entries)
                    backs={str(root/e['ini']):e['backup'] for e in entries}
                    for d in r.records:
                        if d.decision in ('auto_repair','requires_confirmation') and d.file in backs:d.execution='written';d.backup=backs[d.file]
                    r.changes=['已修复：'+e['ini'] for e in entries]
                except Exception as e:
                    if entries:
                        for p,a,b in reversed(edits):
                            if p.read_bytes()==b:atomic(p,a)
                    r.errors.append(str(e))
            elif phase=='face':r.entries=prior or []
        else:r.changes=['候选：'+rel(root,p.path) for p in plans if p.original!=p.patched]
        if phase in ('normal','preview'):
            # Preview uses prospective ordinary output, normal uses current disk.
            for p in plans:
                f=face_plan(p.path,p.patched if phase=='preview' else p.path.read_bytes(),db);r.records.extend(f.records)
                r.face_risks += [f'{rel(root,p.path)} | {x.section}: {x.reason or x.rule_id}' for x in f.records if x.decision in ('requires_confirmation','needs_diagnosis')]
    try:r.log_path=write_reports(root,when,phase,r.records,{'scanned':r.scanned,'modified':r.modified,'face_risks':r.face_risks,'changes':r.changes,'errors':r.errors,'warnings':r.warnings})
    except OSError as e:r.errors.append('日志写入失败：'+str(e))
    return r
