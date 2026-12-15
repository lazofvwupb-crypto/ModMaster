"""SAFE-002: conservative cross-section Fix conflict guard for enhanced rules.

This is a write veto, not an interpreter or a proof that a Fix is necessary.
It deliberately does not delete or move any existing Fix.
"""
from collections import defaultdict
from ..parser import BRANCH, DRAW, FIX, kv


class CallGuard:
    def __init__(self, doc):
        self.doc = doc
        self.edges = defaultdict(set)
        self.parents = defaultdict(set)
        self.fixes = defaultdict(list)
        self.calls = defaultdict(list)
        self.cache = {}
        for sec in doc.sections:
            for line, code in doc.active(sec):
                key, value = kv(code)
                if key not in ('run', 'post run', 'pre run'):
                    continue
                target = value.lower()
                self.calls[sec.key].append((line, key, target))
                match = FIX.fullmatch('run = ' + value)
                if match:
                    self.fixes[sec.key].append((line, key, match[1].lower()))
                elif target in doc.by and target.startswith(('commandlist', 'customshader')):
                    self.edges[sec.key].add(target)
                    self.parents[target].add(sec.key)

    @staticmethod
    def closure(start, graph):
        seen, todo = set(), list(start)
        while todo:
            node = todo.pop()
            if node not in seen:
                seen.add(node)
                todo.extend(graph.get(node, ()))
        return seen

    def check(self, sec, kind):
        """Return (decision, evidence, reason) or None to retain legacy eligibility."""
        key = (sec.key, kind)
        if key not in self.cache:
            self.cache[key] = self._check(sec, kind)
        return self.cache[key]

    def _check(self, sec, kind):
        ancestors = self.closure([sec.key], self.parents)
        # A sibling command called by a common ancestor can also carry a Fix.
        # Do not merge unrelated top-level overrides sharing just a Hash.
        related = self.closure(ancestors, self.edges)
        conflicts = sorted(n for n in related - {sec.key} if self.fixes[n])
        if not conflicts:
            # Preserve stand-alone legacy rules. Only cross-section call
            # contexts get this new conservative veto for opaque targets.
            if len(related)>1 or self.edges.get(sec.key):
                unknown = []
                for n in sorted(related):
                    for line, phase, target in self.calls[n]:
                        if (target not in self.edges[n] and not FIX.fullmatch('run = '+target)
                            and not target.startswith(('commandlist\\texfx\\', 'commandlist\\global\\texfx\\', 'commandlist\\global\\gimi\\'))):
                            unknown.append(f'{self.doc.by[n].name} 第 {line+1} 行：{target}')
                if unknown:
                    return ('needs_diagnosis', unknown, 'SAFE-002：关联调用链存在未知调用，禁止新增 Fix')
                indegree = {n:len(self.parents[n] & related) for n in related}
                ready = [n for n in related if indegree[n]==0]
                visited = 0
                while ready:
                    n = ready.pop(); visited += 1
                    for child in self.edges[n] & related:
                        indegree[child] -= 1
                        if indegree[child]==0: ready.append(child)
                if visited != len(related):
                    return ('needs_diagnosis', ['本地命令调用存在循环'], 'SAFE-002：循环调用路径不明，禁止新增 Fix')
            return None
        evidence = [f'相关区块已有 Fix：{self.doc.by[n].name}（第'+
                    '、'.join(str(i+1) for i,_,_ in self.fixes[n])+'行）' for n in conflicts]
        # Only label an obvious straight-line call/return pattern no_change.
        # Other orders, conditional callers, multiple hops, mixed Fix types or
        # nested drawing are ambiguous, not proof of a missing repair.
        direct = self.parents.get(sec.key, set())
        child = self.doc.active(sec)
        simple = bool(direct) and ancestors == direct | {sec.key} and set(conflicts) == direct
        simple = simple and not self.calls[sec.key] and not any(DRAW.match(c) for _,c in child)
        for name in direct if simple else ():
            parent = self.doc.by[name]
            active = self.doc.active(parent)
            positions = [j for j,(_,c) in enumerate(active) if kv(c)[0]=='run' and kv(c)[1].lower()==sec.key]
            if (not parent.key.startswith('textureoverride') or any(BRANCH.match(c) for _,c in active)
                or len(positions)!=1 or len(self.calls[name])!=2 or len(self.fixes[name])!=1):
                simple=False; break
            pos=positions[0]+1
            match=FIX.fullmatch(active[pos][1]) if pos<len(active) else None
            if (not match or match[1].lower()!=kind.lower()
                or any(kv(c)[0].removeprefix('post ').removeprefix('pre ').startswith('ps-t') for _,c in active[pos+1:])):
                simple=False; break
        if simple:
            return ('no_change', evidence+['全部直接调用者在子命令返回后紧接同类型 Fix'], 'SAFE-002：保留既有调用，禁止在子绑定组重复插入；未验证运行时')
        return ('needs_diagnosis', evidence, 'SAFE-002：关联调用链已有 Fix，但覆盖范围或执行顺序未证实；禁止新增 Fix')
