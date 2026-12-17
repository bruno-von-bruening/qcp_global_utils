import gzip
import io
import lzma
import shutil
from tempfile import NamedTemporaryFile

from . import *

from qcp_global_utils.shell_processes.execution import run_shell_command
from qcp_global_utils.pydantic.pydantic import myBaseModel

@validate_call
def link_file(source:pdtc_file, target:str|None=None, remove_old=True) -> pdtc_file:
    if target is None:
        target='ln.'+os.path.basename(source)
    
    # If the link already exists, unlink it if remove_old is given
    if os.path.islink(target):
        if remove_old:
            print(f"Link {target} already existed, removing it")
            cmd='unlink {target}'
            run_shell_command(cmd)
        else:
            raise Exception(f"Link already exists and overwrite is not permitted")

    cmd=f"ln -s {source} {target}"
    run_shell_command(cmd)
    return target

# Temporary file
class choice(str, Enum):
    tmp = 'temporary'
    src = 'source'
class temporary_file_base(myBaseModel):
    """ Source is the original file, tmp is a copy of it and which specifies which file to use
    """
    source: pdtc_file
    tmp_file: pdtc_file | None
    which:  choice = choice.tmp
    overwrite: bool=False

    @property
    def file(self):
        if self.which==choice.tmp:
            assert self.tmp_file is not None, f"Excepected to use temporary file but none has been define"
            return self.tmp_file
        elif self.which==choice.src:
            return self.source
    def check(self):
        if self.tmp_file is not None:
            assert os.path.isfile(self.source), f"Source file corrupted ({self.source} is not a file): quiting for safety"
            assert os.path.realpath(self.source)!=os.path.realpath(self.tmp_file), \
                f"error in this class tmp_file is source file ({self.source}), dangerous since source could be destroyed"
        return True

class temporary_file(temporary_file_base):
    """
    Recognizes if file is linked or compressed file. 
    If not:
        works with original file
    Else:
        works with uncomprsessed copy of the file
    """
    def __init__(self, fi, copy=False, overwrite=False):
        # In case its a symlink copy to local dir
        source=fi
        info=self.handle_source(source,copy, overwrite=overwrite)
        super().__init__(**info, overwrite=overwrite)

    def handle_source(self,source, copy, overwrite=False):
        # If its a link unlink first
        tmp_file=source

        # Copy file?
        is_link=os.path.islink(tmp_file)
        is_compressed=any([ tmp_file.upper().endswith(ext.upper()) for ext in ['.gz','.xz']])
        if any([is_link, is_compressed, copy]):
            old_file=tmp_file
            tmp_file='tmp.'+os.path.basename(tmp_file)
            run_shell_command(f"cp {os.path.realpath(old_file)} {tmp_file}")
            assert os.path.isfile(tmp_file), f"Expected but does not exist: {tmp_file} (pwd: {os.getcwd()})"
            # which=choice.tmp            

        ## Unpack 
        def decompress(tmp_file, delete_old=False):
            extensions=['gz','xz']
            scripts={ #executbale for the given extension
                'gz':'gzip',
                'xz':'xz',
            }
            def get_ext(tmp_file):
                found=[ x for x in extensions if tmp_file.endswith('.'+x)]
                assert len(found)==1, f"Cannot find extension (options={extensions}) for file: {tmp_file}"
                return found[0]
            ext=get_ext(tmp_file)

            uncomp_file=tmp_file.replace(f".{ext}",'')
            if os.path.isfile(uncomp_file) and not overwrite:
                raise Exception(f"File {uncomp_file} allready exists and overwrite is deativated. Provide overwrite key to {temporary_file} to overwrite.")
            else:
                run_shell_command(f"rm {uncomp_file}")
                
            exec=scripts[ext]
            cmd=f"{exec} -d {'-k' if not delete_old else ''} {tmp_file}"
            run_shell_command(cmd)
            assert os.path.isfile(uncomp_file), f"Cannot find the file that should result from the \'{ext}\'-decompression ({cmd}): {uncomp_file}"
            return uncomp_file
        
        # In case this file is compressed, decompress it and delete the compressed file
        is_compressed=any([ tmp_file.upper().endswith(ext.upper()) for ext in ['.gz','.xz']])
        if is_compressed:
            tmp_file=decompress(tmp_file, delete_old=True)
            

        # Assert the file lies in this directory and it exists
        def check_same_dir(tmp_file):
            return os.path.relpath(os.path.dirname(os.path.realpath(tmp_file)),os.getcwd())=='.'
        #if tmp_file is not None:
        #    if not check_same_dir(tmp_file): raise Exception(f"Tmp file should be in present working directory ({os.getcwd()})\n{tmp_file}")

        if any([is_link, is_compressed, copy]):
            assert check_same_dir(tmp_file), f"Expected temporary file to be in pwd: {os.getcwd()} {tmp_file}"

        the_which=choice.tmp
        return dict(
            source=source,
            tmp_file=tmp_file,
            which=the_which
        )

    def remove_tmp(self, verbose=True):
        if self.tmp_file is not None:
            print(self.tmp_file)
            self.check()
            cmd=f"rm {self.tmp_file}"
            run_shell_command(cmd)
            if verbose: print(f"Deleted temporary file {self.tmp_file}")
    def remove_src(self, verbose=True):
        self.check()
        cmd=f"rm {self.source}"
        run_shell_command(cmd)
        if verbose: print(f"Deleted source file {self.tmp_file}")
    @val_call
    def delete_all(self, tag=Literal['tmp','temporary','source','src','all'] , verbose=True):
        if tag in ['tmp','temporary']:
            self.remove_tmp(verbose=verbose)
        elif tag in ['src','source']:
            self.remove_src(verbose=verbose)
        elif tag in ['all']:
            self.remove_src(verbose=verbose)
            self.remove_tmp(verbose=verbose)

_COMPRESSED_OPENERS = {".gz": gzip.open, ".xz": lzma.open}


def _data_filename(the_file):
    filename = os.fspath(the_file).lower()
    stem, suffix = os.path.splitext(filename)
    return stem if suffix in _COMPRESSED_OPENERS else filename


def is_json_file(the_file) -> bool:
    """Recognize JSON filenames, including compressed files."""
    return _data_filename(the_file).endswith((".json", ".jsn"))


def is_yaml_file(the_file) -> bool:
    """Recognize YAML filenames, including compressed files."""
    return _data_filename(the_file).endswith((".yaml", ".yml"))


@val_call
def is_json_or_yaml(the_file) -> bool:
    """Recognize plain or compressed JSON and YAML filenames."""
    return is_json_file(the_file) or is_yaml_file(the_file)


@val_call
def load_json_or_yaml(the_file) -> Tuple[dict, list]:
    """Parse a plain, gzip, or XZ file directly from its input stream."""
    try:
        if is_json_file(the_file):
            load = json.load
        elif is_yaml_file(the_file):
            load = yaml.safe_load
        else:
            raise ValueError(f"Unknown file extension: {the_file}")
        suffix = os.path.splitext(os.fspath(the_file))[1].lower()
        opener = _COMPRESSED_OPENERS.get(suffix, open)
        with opener(the_file, "rt") as stream:
            return load(stream)
    except Exception as ex:
        raise Exception(f"Could not process file ('{the_file}') as yaml or json file:\n error={ex}") from ex


@val_call
def dump_content_to_file(content, output_file: str, *, compact_json: bool = False) -> pdtc_file:
    """Atomically write plain, gzip, or XZ JSON/YAML and return the output path.

    compact_json removes JSON separator whitespace and rejects non-finite numbers.
    """
    if is_json_file(output_file):
        dump = json.dump
        options = {"separators": (",", ":"), "allow_nan": False} if compact_json else {}
    elif is_yaml_file(output_file):
        dump = yaml.safe_dump
        options = {}
    else:
        raise ValueError(f"No default dumping procedure implemented for this extension: {output_file}")

    suffix = os.path.splitext(output_file)[1].lower()
    opener = _COMPRESSED_OPENERS.get(suffix)
    temporary = NamedTemporaryFile(dir=os.path.dirname(output_file) or ".", delete=False)
    try:
        with temporary:
            stream = opener(temporary, "wt") if opener else io.TextIOWrapper(temporary)
            with stream:
                dump(content, stream, **options)
        os.replace(temporary.name, output_file)
    finally:
        if os.path.lexists(temporary.name):
            os.unlink(temporary.name)
    return output_file


@validate_call
def compress_file(
    the_file: pdtc_file,
    compression_type: Literal["xz", "gz"] = "xz",
    compression_level: int | None = None,
    *,
    keep_source: bool = False,
    overwrite: bool = False,
) -> pdtc_file:
    """Stream a regular file to a sibling archive and return the archive path.

    Publish the complete archive atomically before removing the source.
    An existing archive raises FileExistsError unless overwrite is enabled.
    """
    if os.path.islink(the_file) or not os.path.isfile(the_file):
        raise ValueError(f"expected a regular source file: {the_file}")
    if the_file.endswith(f".{compression_type}"):
        raise ValueError(f"source already has the .{compression_type} suffix: {the_file}")
    if not keep_source and os.stat(the_file).st_nlink > 1:
        raise ValueError(f"source has multiple hard links: {the_file}")

    archive = f"{the_file}.{compression_type}"
    if not overwrite and os.path.lexists(archive):
        raise FileExistsError(archive)
    level = 6 if compression_level is None else compression_level
    output = NamedTemporaryFile(dir=os.path.dirname(archive) or ".", delete=False)
    temporary = output.name
    try:
        with output, open(the_file, "rb") as source:
            if compression_type == "xz":
                stream = lzma.LZMAFile(output, "wb", preset=level)
            else:
                stream = gzip.GzipFile(filename=os.path.basename(the_file), mode="wb",
                                       fileobj=output, compresslevel=level)
            with stream:
                shutil.copyfileobj(source, stream)
        shutil.copystat(the_file, temporary)
        if overwrite:
            os.replace(temporary, archive)
        else:
            # Link atomically so a concurrent publisher cannot be overwritten.
            os.link(temporary, archive)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)
    if not keep_source:
        os.unlink(the_file)
    return archive
