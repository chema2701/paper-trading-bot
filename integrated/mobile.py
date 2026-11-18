"""Prepare and verify a separate tailnet-only Serve listener; never use Funnel."""
import copy
import http.client
import json
import re
import subprocess

PORT='8443'
TARGET='http://127.0.0.1:8792'


def status():
    result=subprocess.run(['tailscale','serve','status','--json'],capture_output=True,text=True,timeout=8)
    if result.returncode:raise ValueError('Tailscale Serve no accesible: revisa sesión y permisos del servicio')
    return json.loads(result.stdout)


def inspect(config):
    hosts=[host.rsplit(':',1)[0] for host,web in config.get('Web',{}).items() if host.endswith(':443') and web.get('Handlers',{}).get('/',{}).get('Proxy')=='http://127.0.0.1:8787']
    if len(hosts)!=1 or not re.fullmatch(r'[a-z0-9-]+\.[a-z0-9-]+\.ts\.net',hosts[0]):raise ValueError('Ruta del protocolo en 443 no reconocida; no cambiar Serve')
    host=hosts[0]+':'+PORT;web=config['Web'].get(host);listener=config.get('TCP',{}).get(PORT)
    if any(config.get('AllowFunnel',{}).values()) or config.get('Foreground') or config.get('Services'):raise ValueError('Funnel u otros servicios especiales presentes; revisar antes de cambiar Serve')
    if any(key.endswith(':'+PORT) and key!=host for key in config['Web']):raise ValueError('Puerto privado ocupado')
    ready=web=={'Handlers':{'/':{'Proxy':TARGET}}} and listener=={'HTTPS':True}
    if not ready and (web is not None or listener is not None):raise ValueError('8443 ocupado por otra ruta; no sobrescribir')
    return 'https://'+host,ready


def configure(apply=False):
    before=status();origin,ready=inspect(before)
    print('Ruta privada:',origin,'→',TARGET,'· protocolo 443 → 8787 se conserva.')
    print('Acceso según ACL de tu tailnet y contraseña del panel. No configura Funnel ni firewall.')
    if not apply or ready:return
    from .launcher import RELEASE
    conn=http.client.HTTPConnection('127.0.0.1',8792,timeout=3)
    try:
        conn.request('GET','/api/build');result=conn.getresponse()
        if result.status!=200:raise ValueError('Abre primero la candidata actual en el PC')
        build=json.loads(result.read(2048))
        if build.get('release')!=RELEASE or build.get('mobile_origin')!=origin or build.get('simulation') is not False:raise ValueError('Candidata u origen privado no verificados; no crear ruta')
    finally:conn.close()
    if status()!=before:raise ValueError('Configuración de Serve cambió; revisar de nuevo')
    subprocess.run(['tailscale','serve','--bg','--https='+PORT,TARGET],check=True,timeout=20)
    after=status();actual,ready=inspect(after)
    rest=copy.deepcopy(after);rest['TCP'].pop(PORT,None);rest['Web'].pop(origin[8:],None)
    if not ready or actual!=origin or rest!=before:raise ValueError('No se pudo verificar conservación de rutas; revisar tailscale serve status')
    print('Ruta privada verificada. Conecta Tailscale en el Samsung y abre',origin)
