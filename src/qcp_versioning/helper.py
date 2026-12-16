from qcp_global_utils.util.import_helper import *
from importlib import import_module
import re

from packaging.version import Version as PEP440Version

from qcp_global_utils.pydantic.pydantic import myBaseModel

from . import *
VERSION_EXPECTED_FORM_READABLE='[v]X.Y.Z[+<commit_hash>][.d<dirtyinfo>]'
# Why does this not match 0.1.1.dev23+g50eb2b584.d20260127?
# VERSION_EXPECTED_FORM
VERSION_1=r'v?(\d+)\.(\d+)(\.(\d+))?(?:\.dev\d+)?'
VERSION_EXPECTED_FORM = VERSION_1+r'(?:\+g?[0-9a-fA-F]+(?:\.d\d+)?)?'


from pydantic import BaseModel


def installed_commit_id(package_name: str, version: str) -> str | None:
    """Read the setuptools-scm commit for a build without a local version label."""
    if not re.fullmatch(VERSION_1, version):
        return None
    module_name = f"{package_name}._version"
    try:
        version_module = import_module(module_name)
    except ModuleNotFoundError as error:
        if error.name in (package_name, module_name):
            return None
        raise
    commit_id = getattr(version_module, "__commit_id__", None)
    if isinstance(commit_id, str) and re.fullmatch(r"g?[0-9a-fA-F]{7,64}", commit_id):
        return commit_id.removeprefix("g")
    return None


@val_call
def get_version_hash(version_tag:str, package_name:str|None=None) -> str:

    assert re.fullmatch(VERSION_EXPECTED_FORM, version_tag), f"Cannot process version {version_tag} of package {package_name}. Expected format: {VERSION_EXPECTED_FORM_READABLE}"

    version_lead,*meta=version_tag.split('+')
    # analayse version lead should be like 0.1 or 0.1.1 etc
    assert re.fullmatch(VERSION_1, version_lead), f"Version lead should match {VERSION_1} ({version_lead})"
    # version_lead=version_lead.lstrip('v')
    # parts=version_lead.split('.')
    # if len(parts)==2:
    #     parts.append('0')  # patch=0 if not provided

    # for key, part in zip(['major','minor','patch'], parts):
    #     setattr(version_tag, key, int(part))
    if version_lead=='unknown':
        warn(f"{package_name}: provided unknown version, will use the main branch")
        return 'main'
    else:
        # Handle the meta
        if len(meta)<1:
            commit = installed_commit_id(package_name, version_tag) if package_name else None
            if commit is None:
                raise ValueError(f"{package_name or version_tag} has no recorded Git revision")
            return commit
        else:
            if len(meta)>1:
                raise Exception(f"Cannot process version {version_tag}. Expected format: {VERSION_EXPECTED_FORM_READABLE} (meta is {meta})")
            version,*tags=meta[-1].split('.')
            if len(tags)>0:
                if len(tags)>1:
                    raise Exception(f"Cannot process version {version}. Expected format: {VERSION_EXPECTED_FORM_READABLE} (tags are {tags})")
                dirty=tags[0]
                assert re.match(r'd.*', dirty), f"Cannot process version {version}. Expected format: {VERSION_EXPECTED_FORM_READABLE} (found dirty tag {dirty})"
                warn(f"{package_name}: version {version} is dirty ({dirty}), please check if you should commit something!")

        # If hash comes from git, it starts with 'g' (that's what we expect since we work with git)
        # Notably the has may be longer since git truncates in app display to 7 chars
        assert version.startswith('g'), f"Version should come from git! Found {version} but should start with 'g'"
        version=version[1:]
        return version
def check_version(version_tag):
    assert re.fullmatch(VERSION_EXPECTED_FORM, version_tag), f"Cannot process version {version_tag}. Expected format: {VERSION_EXPECTED_FORM_READABLE}"

class Version(myBaseModel):
    major: int
    minor: int
    patch: int|None=None # could be dev[i]
    dev: int|None=None # could be dev[i]
    commit_hash: str|None = None
    dirty_info: int|str|None = None
    dirty_date: Tuple[int,int,int]|None = None
    @property
    def string(self):
        version = ".".join(str(part) for part in (self.major, self.minor, self.patch) if part is not None)
        if self.dev is not None:
            version += f".dev{self.dev}"
        if self.commit_hash is not None:
            version += f"+g{self.commit_hash}"
            if self.dirty_info is not None:
                version += f"d{self.dirty_info}"
            if self.dirty_date is not None:
                year, month, day = self.dirty_date
                version += f".d{year:04d}{month:02d}{day:02d}"
        return version
class Version(Version):
    def __init__(self,*args,**kwargs):
        if len(args)==1:
            assert len(kwargs)==0, f"Both kwargs and args provided"
            ver=args[0]
            assert isinstance(ver,str), f"Not a string {ver}"
            check_version(ver)
            parsed = PEP440Version(ver)
            kwargs = dict(zip(("major", "minor", "patch"), parsed.release))
            kwargs["dev"] = parsed.dev

            _, _, local = ver.partition("+")
            if local:
                git_tag, _, date = local.partition(".d")
                kwargs["commit_hash"] = git_tag.removeprefix("g")
                if date:
                    if len(date) != 8:
                        raise ValueError(f"Expected an eight-digit dirty date in {ver}")
                    kwargs["dirty_date"] = (int(date[:4]), int(date[4:6]), int(date[6:]))

        elif len(args)>1: raise Exception(f"Expected none or one positional argument got {len(args)}")
        super().__init__(**kwargs)
    def disagreements(self, other_version:Version):
        this, other= [ x.model_dump() for x in [self, other_version] ]
        non_critical=['dirty_date']
        disagreements=dict()
        for k,v1 in [ (k,v) for  k,v in this.items() if k not in non_critical ]:
            v2=other[k]
            if v1!=v2:
                disagreements.update({k:(v1,v2)})
        return disagreements




