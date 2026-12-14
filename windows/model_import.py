"""Import a model into an isolated folder after validating its archive and references."""
import base64
import io
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path
from model_share import MAX_FILES, MAX_PACKAGE, _safe_name, model_files, model_key

MAX_UPLOAD = 64 * 1024 * 1024

def import_package(data, destination):
    entries = data.get('entries')
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_FILES:
        raise ValueError('Выберите папку или ZIP с моделью (до 128 файлов).')
    files = []
    total = 0
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('data'), str):
            raise ValueError('Некорректные данные файла.')
        try:
            raw = base64.b64decode(entry['data'], validate=True)
        except (ValueError, TypeError):
            raise ValueError('Не удалось прочитать файл.')
        total += len(raw)
        if total > MAX_UPLOAD:
            raise ValueError('Импорт ограничен 64 МиБ.')
        files.append((_safe_name(entry.get('name')), raw))
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='import-', dir=destination) as tmp:
        work = Path(tmp) / 'files'
        work.mkdir()
        if data.get('zipped') is True:
            if len(files) != 1:
                raise ValueError('Выберите один ZIP-архив.')
            try:
                with zipfile.ZipFile(io.BytesIO(files[0][1])) as archive:
                    members = [x for x in archive.infolist() if not x.is_dir()]
                    if not 1 <= len(members) <= MAX_FILES or sum(x.file_size for x in members) > MAX_PACKAGE:
                        raise ValueError('Слишком много файлов или слишком большой архив.')
                    files = []
                    for entry in members:
                        name = _safe_name(entry.filename)
                        if stat.S_ISLNK(entry.external_attr >> 16) or entry.flag_bits & 1:
                            raise ValueError('Архив содержит неподдерживаемые файлы.')
                        files.append((name, archive.read(entry)))
            except (zipfile.BadZipFile, RuntimeError) as exc:
                raise ValueError('Не удалось открыть ZIP-архив.') from exc
        seen = set()
        for name, raw in files:
            if name.casefold() in seen:
                raise ValueError('В архиве повторяются имена файлов.')
            seen.add(name.casefold())
            target = work.joinpath(*name.split('/'))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        models = list(work.rglob('*.model3.json'))
        if len(models) != 1:
            raise ValueError('В папке или архиве должна быть одна модель .model3.json.')
        model = models[0]
        required = model_files(model)
        key = model_key(model)
        dest = destination / key
        if not dest.exists():
            stage = Path(tmp) / 'model'
            stage.mkdir()
            for source in required:
                target = stage / source.relative_to(model.parent)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            stage.rename(dest)
        return dest / model.name
