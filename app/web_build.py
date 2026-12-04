"""Identify the running service and the assets used by its workbench page."""
from hashlib import sha256
import re


ASSET = re.compile(r'((?:src|href)=")(/static/([\w.-]+\.(?:js|css|svg)))(?:\?[^"]*)?"')


class WorkbenchBuild:
    def __init__(self, root, version):
        self.web = root/'web'
        self.service = sha256(version.encode())
        for file in sorted((root/'app').glob('*.py')):
            self.service.update(file.name.encode() + b'\0' + sha256(file.read_bytes()).digest())

    def page(self):
        source = (self.web/'index.html').read_text(encoding='utf-8')
        digest = self.service.copy()
        digest.update(source.encode())
        for name in sorted({match[2] for match in ASSET.findall(source)}):
            digest.update(name.encode() + b'\0' + sha256((self.web/name).read_bytes()).digest())
        build = digest.hexdigest()[:20]
        html = source.replace('__WORKBENCH_BUILD__', build)
        return build, ASSET.sub(lambda m: f'{m[1]}{m[2]}?build={build}"', html)
