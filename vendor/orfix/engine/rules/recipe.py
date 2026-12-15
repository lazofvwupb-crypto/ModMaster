"""Historical exact material recipe; subject to identity and hash guards."""
from ..parser import *
from ..diagnostics import decision
import hashlib
CIT_ORIG={'2df4453b1ca0f1537d6c9a030bd94f99adf5425b4cc274444b0eb4227c019d06','8b4f568f4aac0f4db3fbeb253408a7925195b65426b5721f3db833eed041140f'}
CIT_FIXED='50436707bfeab618a9b4d64717d9540d030477f6e23763706654147582a87b99'
def recipe(d):
    if d.path.name.lower()!='citlali.ini':return d.data,[],False
    h=hashlib.sha256(d.data).hexdigest()
    if h==CIT_FIXED:return d.data,[],True
    if h not in CIT_ORIG:return d.data,[],False
    s=Section('Citlali exact recipe',0,len(d.lines))
    if not all(safe_file(d.path.parent,n) for n in ['CitlaliBody.ib','CitlaliBodyTexfx.dds','CitlaliBodyDiffuse.dds','CitlaliBodyLightMap.dds']):return d.data,[decision(d,s,'TEX-RECIPE-001','needs_diagnosis',[],'专项资源缺失')],True
    out=(Path(__file__).resolve().parents[1]/'known_fixes/Citlali_high_priest_verified_v2.ini').read_bytes()
    if hashlib.sha256(out).hexdigest()!=CIT_FIXED:raise ValueError('专项资源 SHA-256 不匹配')
    return out,[decision(d,s,'TEX-RECIPE-001','auto_repair',['精确 SHA-256','必需资源存在'],patch=out)],True

