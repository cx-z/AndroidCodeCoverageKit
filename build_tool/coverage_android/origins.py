"""Resolved artifact class provenance, independent of Gradle intermediates names."""

import io
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET
from .identity import digest


def artifacts(export):
    """Read public resolved jars/AARs; bind each original class to its component."""
    owners,descriptors,namespaces = {},[],{}
    for artifact in export["artifacts"]:
        path = Path(artifact["file"])
        raw = path.read_bytes()
        if digest(raw) != artifact['sha256']:
            raise ValueError('resolved artifact changed after the build')
        descriptor = dict(component=artifact["component"],filename=path.name,sha256=digest(raw),namespace=None)
        descriptors.append(descriptor)
        # Project compiler outputs supply the original identity. Project AAR
        # entries are used only for generated classes without source (R etc.).
        archives = [(raw,artifact)]
        if path.suffix == ".aar":
            with ZipFile(io.BytesIO(raw)) as aar:
                namespace = ET.fromstring(aar.read('AndroidManifest.xml')).get('package')
                if not namespace:
                    raise ValueError('resolved AAR has no resource namespace')
                descriptor['namespace'] = namespace
                namespaces.setdefault(namespace,set()).add(artifact['project'] or 'external:'+artifact['component'])
                archives = []
                for name in aar.namelist():
                    if name != 'classes.jar' and not (name.startswith('libs/') and name.endswith('.jar')):
                        continue
                    data = aar.read(name)
                    origin = artifact
                    if artifact['project'] is not None and name.startswith('libs/'):
                        origin = dict(component='project-file:'+artifact['project']+':'+name,project=None,file=name)
                        descriptors.append(dict(component=origin['component'],filename=Path(name).name,sha256=digest(data),namespace=None))
                    archives.append((data,origin))
        for archive,origin in archives:
            with ZipFile(io.BytesIO(archive)) as jar:
                for name in jar.namelist():
                    if not name.endswith(".class") or name.startswith("META-INF/") or name == "module-info.class":
                        continue
                    internal = name[:-6]
                    entry = (origin,jar.read(name))
                    owners.setdefault(internal,[]).append(entry)
    return owners,descriptors,namespaces
