"""H3-only backend settings; independent of Modex and image hosting."""
from dataclasses import dataclass, field
from pathlib import Path
import os
from urllib.parse import urlsplit
from dotenv import dotenv_values

APP_DIR=Path(__file__).resolve().parent

@dataclass(frozen=True)
class H3Settings:
    base_url: str
    api_key: str = field(repr=False)
    ca_bundle: Path
    data_dir: Path

    @classmethod
    def from_env(cls):
        values={**dotenv_values(APP_DIR/'.env',encoding='utf-8-sig'),**os.environ}
        cert=Path(values.get('H3_CA_BUNDLE') or 'config/certs/h3-server.pem')
        if not cert.is_absolute():cert=APP_DIR/cert
        return cls((values.get('H3_BASE_URL') or '').strip().rstrip('/'),
                   (values.get('H3_API_KEY') or '').strip(),cert.resolve(),APP_DIR/'output/h3')

    def validate(self):
        url=urlsplit(self.base_url)
        try:port=url.port
        except ValueError:raise ValueError('H3 服务地址的端口无效。') from None
        if url.scheme!='https' or not url.hostname or url.username or url.password or url.path or url.query or url.fragment:
            raise ValueError('H3_BASE_URL 必须是 HTTPS 服务根地址，不带接口路径或账户信息。')
        if not self.api_key:raise ValueError('请配置后端 H3_API_KEY 后重启应用。')
        if not self.ca_bundle.is_file():raise ValueError('H3 公开证书不存在，请检查 H3_CA_BUNDLE。')

def configuration_notice():
    try:H3Settings.from_env().validate()
    except ValueError as exc:return f'MiniMax-H3 未就绪：{exc}'
    return 'MiniMax-H3 已配置 · 通过内网 HTTPS 调用'
