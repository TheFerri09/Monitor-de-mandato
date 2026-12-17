#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Monitor de Mandatos — Baleia Rossi e Marussa Boldrin
====================================================
Painel visual (abre no navegador) que mostra:
  • notícias em alta, gerais e sobre cada deputado;
  • termômetro (0-100) de quanto cada notícia é boa para cada um comentar;
  • se a notícia tem ligação com algum projeto deles;
  • acompanhamento dos projetos dos dois, com aviso na tela quando um projeto ANDA.

Só usa a biblioteca padrão do Python 3.8+.

  python3 monitor.py              abre o painel (o mesmo que "painel")
  python3 monitor.py configurar   assistente de configuração
  python3 monitor.py verificar    faz uma verificação completa e sai
"""
import argparse
import hashlib
import html
import json
import os
import re
import socket
import ssl
import zipfile
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSAO = "2.11.0"
# Repositórios no GitHub onde ficam as versões novas, na ordem em que são procurados.
# O primeiro é público e guarda só os instaladores; o segundo (o do código) pode virar privado.
REPOS_ATUALIZACAO = ["TheFerri09/Monitor-de-mandato-versoes", "TheFerri09/Monitor-de-mandato"]
REPO_ATUALIZACAO = REPOS_ATUALIZACAO[0]
BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.environ.get("MONITOR_CONFIG", os.path.join(BASE, "config.json"))
DADOS = os.path.join(BASE, "dados")
ESTADO = os.path.join(DADOS, "estado.json")
LOG = os.path.join(DADOS, "monitor.log")
PAINEL = os.path.join(BASE, "painel.html")
UA = "Mozilla/5.0 (monitor-mandatos/%s)" % VERSAO
CAMARA_API = "https://dadosabertos.camara.leg.br/api/v2"
GNEWS = "https://news.google.com/rss%s?%shl=pt-BR&gl=BR&ceid=BR:pt-419"
TIPOS_AUTO = ["PL", "PLP", "PEC", "PDL"]

STOP = set("""a o as os de da do das dos e em no na nos nas um uma uns umas para pra por
com que se ao aos sobre como mais pelo pela pelos pelas ou entre sem sua seu suas seus
nao sim ja ate apos isso esta este essa esse dispoe altera lei leis institui acrescenta
redacao providencias outras outros dar artigo art federal nacional decreto paragrafo
inciso fim modo forma ser sao foi tem diz contra novo nova anos ano estabelece cria
regulamenta trata termos objetivo vigencia data publicacao""".split())

DELICADAS = ["morte", "morre", "morreu", "tragedia", "assassin", "estupro", "escandalo",
             "corrupcao", "investiga", "preso", "prisao", "denuncia", "acidente", "vitima",
             "chacina", "suspeito", "propina", "luto", "desvio"]


def novo_deputado(nome):
    return {"nome": nome, "id": None, "auto": True, "desde": "2015-01-01", "temas": [], "cidades": [], "projetos": []}


PADRAO = {
    "deputados": [novo_deputado("Baleia Rossi"), novo_deputado("Marussa Boldrin")],
    "noticias": {"usar_google_news": True, "buscar_por_nome": True, "feeds_extras": [], "tamanho_ranking": 25},
    "intervalo_minutos": 30,
    "porta": 8765,
    "whatsapp": {"provedor": "nenhum", "destinatarios": []},
    "alertas": {"silencio": True, "silencio_de": "22:00", "silencio_ate": "07:00", "som": True},
    "atualizacao": {"automatica": True},
    "sem_relacao": [],  # ligações notícia-projeto que o usuário marcou como "não tem relação"
    "equipe": [],       # nomes da equipe, para dividir quem comenta cada pauta
    "transparencia_chave": "",  # chave gratuita da API do Portal da Transparência (emendas)
    "datas": [],        # datas próprias: "dd/mm Texto" (aniversário de cidade, evento da base...)
    "senha": None,      # senha do painel (guardada só como hash)
    "metas": {"comentadas_semana": 10, "aproveitamento": 60, "horas": 4, "por_pessoa": 3},  # metas semanais da equipe
}

TRAVA = threading.Lock()      # protege o estado
TRAVA_CFG = threading.Lock()  # protege o config.json
RODANDO = threading.Event()   # verificação em andamento


# --------------------------------------------------------------------------- util
def log(msg):
    os.makedirs(DADOS, exist_ok=True)
    linha = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        print(linha)
    except Exception:
        pass
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(linha + "\n")


def agora_iso():
    return datetime.now().isoformat(timespec="seconds")


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def tokens(s):
    return {w for w in re.findall(r"[a-z0-9]{3,}", norm(s)) if w not in STOP}


def contem(texto_norm, frase):
    f = norm(frase).strip()
    return bool(f) and re.search(r"(?<![a-z0-9])" + re.escape(f) + r"(?![a-z0-9])", texto_norm) is not None


_CTX = []


def contexto_ssl():
    """No Mac, o Python que vem junto não acha os certificados sozinho: usa os do próprio macOS."""
    if _CTX:
        return _CTX[0]
    ctx = None
    if sys.platform == "darwin":
        caminhos = ssl.get_default_verify_paths()
        if not (caminhos.cafile and os.path.exists(caminhos.cafile)):
            pem = os.path.join(DADOS, "certificados.pem")
            try:
                if not os.path.exists(pem) or time.time() - os.path.getmtime(pem) > 7 * 86400:
                    saida = subprocess.run(["/usr/bin/security", "find-certificate", "-a", "-p",
                                            "/System/Library/Keychains/SystemRootCertificates.keychain"],
                                           capture_output=True, timeout=60).stdout
                    if b"BEGIN CERTIFICATE" in saida:
                        os.makedirs(DADOS, exist_ok=True)
                        with open(pem, "wb") as f:
                            f.write(saida)
                ctx = ssl.create_default_context(cafile=pem)
            except Exception as e:
                log("Certificados do macOS indisponíveis: %s" % e)
    _CTX.append(ctx)
    return ctx


def http_get(url, accept=None, timeout=25, headers=None):
    req = urllib.request.Request(url, headers=dict({"User-Agent": UA, "Accept": accept or "*/*"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout, context=contexto_ssl()) as r:
        return r.read()


def http_json(url):
    return json.loads(http_get(url, accept="application/json").decode("utf-8"))


def ler_json(caminho, padrao):
    if not os.path.exists(caminho):
        return json.loads(json.dumps(padrao))
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def gravar_json(caminho, dados):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def carregar_config():
    cfg = ler_json(CONFIG, PADRAO)
    for k, v in PADRAO.items():
        cfg.setdefault(k, json.loads(json.dumps(v)))
    return cfg


# ------------------------------------------------------------------- notificação
def notificar(cfg, estado, tipo, deputado, titulo, texto, link=""):
    """Guarda o aviso para o painel (e manda no WhatsApp, se configurado)."""
    n = {"id": hashlib.sha1((tipo + deputado + titulo + texto + agora_iso()).encode()).hexdigest()[:12],
         "tipo": tipo, "deputado": deputado, "titulo": titulo, "texto": texto, "link": link,
         "quando": agora_iso(), "lida": False}
    estado.setdefault("notificacoes", []).insert(0, n)
    del estado["notificacoes"][300:]
    log("AVISO [%s] %s — %s" % (tipo, deputado, titulo))
    wa = cfg.get("whatsapp", {})
    if wa.get("provedor") == "callmebot":
        msg = "*%s*\n%s\n%s\n%s" % (titulo, deputado, texto, link)
        for d in wa.get("destinatarios", []):
            try:
                q = urllib.parse.urlencode({"phone": d["telefone"], "text": msg, "apikey": d["apikey"]})
                http_get("https://api.callmebot.com/whatsapp.php?" + q)
            except Exception as e:
                log("ERRO WhatsApp: %s" % e)


# ----------------------------------------------------------------------- Projetos
def buscar_deputado(nome):
    for extra in ({}, {"dataInicio": "2015-01-01"}):
        q = urllib.parse.urlencode(dict({"nome": nome}, **extra))
        dados = http_json("%s/deputados?%s" % (CAMARA_API, q)).get("dados", [])
        if dados:
            vistos, unicos = set(), []
            for d in dados:
                if d["id"] not in vistos:
                    vistos.add(d["id"])
                    unicos.append(d)
            return unicos
    return []


def resolver_camara(identificacao):
    m = re.match(r"\s*([A-Za-z]+)\s*n?[º°.]?\s*(\d+)\s*/\s*(\d{2,4})\s*$", identificacao)
    if not m:
        raise ValueError("formato esperado: PL 1234/2023")
    sigla, numero, ano = m.group(1).upper(), int(m.group(2)), int(m.group(3))
    ano += 2000 if ano < 100 else 0
    q = urllib.parse.urlencode({"siglaTipo": sigla, "numero": numero, "ano": ano})
    dados = http_json("%s/proposicoes?%s" % (CAMARA_API, q)).get("dados", [])
    if not dados:
        raise ValueError("%s %d/%d não encontrado na Câmara" % (sigla, numero, ano))
    return dados[0]["id"], "%s %d/%d" % (sigla, numero, ano), dados[0].get("ementa", "")


def projetos_do_autor(id_dep, desde):
    url = "%s/proposicoes?%s" % (CAMARA_API, urllib.parse.urlencode({
        "idDeputadoAutor": id_dep, "siglaTipo": ",".join(TIPOS_AUTO), "dataApresentacaoInicio": desde,
        "ordem": "DESC", "ordenarPor": "id", "itens": 100}))
    achados, paginas = [], 0
    while url and paginas < 20:
        r = http_json(url)
        achados += r.get("dados", [])
        url = next((l["href"] for l in r.get("links", []) if l.get("rel") == "next"), None)
        paginas += 1
    return achados


def link_camara(pid):
    return "https://www.camara.leg.br/proposicoesWeb/fichadetramitacao?idProposicao=%s" % pid


def descobrir(cfg, estado, dep):
    if not dep.get("id") or not dep.get("auto"):
        return
    hoje = datetime.now().strftime("%Y-%m-%d")
    desc = estado.setdefault("descoberta", {})
    if desc.get(dep["nome"]) == hoje:
        return
    primeira = dep["nome"] not in desc
    try:
        props = projetos_do_autor(dep["id"], dep.get("desde", "2015-01-01"))
    except Exception as e:
        log("ERRO ao buscar projetos de %s: %s" % (dep["nome"], e))
        return
    existentes = {p.get("id") for p in dep["projetos"]}
    for d in props:
        if d["id"] in existentes:
            continue
        ident = "%s %s/%s" % (d.get("siglaTipo"), d.get("numero"), d.get("ano"))
        dep["projetos"].append({"tipo": "camara", "id": d["id"], "identificacao": ident, "apelido": "",
                                "palavras_chave": [], "ementa": d.get("ementa", ""), "automatico": True})
        if not primeira:
            notificar(cfg, estado, "novo", dep["nome"], "Novo projeto: " + ident, d.get("ementa", "")[:400], link_camara(d["id"]))
    desc[dep["nome"]] = hoje
    log("%s: %d projetos de autoria" % (dep["nome"], len(props)))


def situacao(p):
    if p.get("tipo") == "camara":
        d = http_json("%s/proposicoes/%s" % (CAMARA_API, p["id"]))["dados"]
        st = d.get("statusProposicao") or {}
        return {"assinatura": "|".join(str(st.get(k, "")) for k in ("dataHora", "sequencia", "siglaOrgao", "descricaoTramitacao", "despacho")),
                "data": st.get("dataHora") or "", "orgao": st.get("siglaOrgao") or "",
                "orgao_id": (re.search(r"/orgaos/(\d+)", st.get("uriOrgao") or "") or [None, None])[1],
                "tramitacao": st.get("descricaoTramitacao") or "", "situacao": st.get("descricaoSituacao") or "",
                "despacho": (st.get("despacho") or "").strip()[:600], "ementa": d.get("ementa", ""),
                "link": link_camara(p["id"])}
    # página qualquer (Senado, outra casa): detecta mudança no texto visível
    s = http_get(p["url"]).decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style|noscript|head)[^>]*>.*?</\1>", " ", s)
    s = html.unescape(re.sub(r"<[^>]+>", "\n", s))
    texto = "\n".join(l.strip() for l in s.split("\n") if l.strip())
    return {"assinatura": hashlib.sha256(texto.encode()).hexdigest(), "texto": texto[:100000],
            "data": "", "orgao": "", "tramitacao": "", "situacao": "", "despacho": "", "ementa": p.get("ementa", ""),
            "link": p["url"]}


ETAPAS = ["Apresentado", "Comissões", "Plenário", "Senado", "Sanção"]


def tramitacoes(pid):
    return http_json("%s/proposicoes/%s/tramitacoes" % (CAMARA_API, pid)).get("dados", [])


def etapa(trams, situacao_atual):
    """Em que ponto do caminho o projeto está: 0 Apresentado ... 4 Sanção."""
    e = 0
    for t in trams:
        org = (t.get("siglaOrgao") or "").upper()
        txt = norm(" ".join(str(t.get(k) or "") for k in ("descricaoTramitacao", "despacho", "descricaoSituacao")))
        if org and org not in ("PLEN", "MESA", "CD", "SGM", "CCP", "PR", "GAB"):
            e = max(e, 1)
        if org == "PLEN" and re.search(r"votac|discussao|aprovad|rejeitad|pauta|deliberac", txt):
            e = max(e, 2)
        if re.search(r"remessa ao senado|ao senado federal|enviad[oa] ao senado|remetid[oa] ao senado", txt):
            e = max(e, 3)
        if re.search(r"sancao|norma juridica|transformad[oa] (em|na) lei", txt):
            e = max(e, 4)
    sit = norm(situacao_atual)
    if re.search(r"norma juridica|transformad", sit):
        e = 4
    elif "senado" in sit:
        e = max(e, 3)
    elif "plenario" in sit:
        e = max(e, 2)
    return {"etapa": e, "arquivado": "arquivad" in sit, "virou_lei": bool(re.search(r"norma juridica|transformad", sit))}


def historico_de(trams):
    saida = []
    for t in reversed(trams[-12:]):
        partes = [t.get("descricaoTramitacao") or "", (t.get("despacho") or "").strip()[:220]]
        saida.append({"data": t.get("dataHora") or "", "orgao": t.get("siglaOrgao") or "",
                      "texto": " · ".join(x for x in partes if x)})
    return saida


RELATOR_RE = re.compile(r"(?i)designad[oa]\s+(?:como\s+)?relator[a]?[^,.;:]*?[,:]?\s*(?:o\s+|a\s+)?(?:Dep\.?|Deputad[oa])\s*"
                        r"([A-ZÀ-Úa-zà-ú][^()\n]{2,60}?)\s*\(\s*([A-Za-z]+)\s*[-/]\s*([A-Z]{2})\s*\)")


def relator_de(trams):
    """Último relator designado, lido do texto da tramitação ('Designado Relator, Dep. Fulano (PART-UF)')."""
    for t in reversed(trams):
        m = RELATOR_RE.search((t.get("despacho") or "") + " " + (t.get("descricaoTramitacao") or ""))
        if m:
            return {"nome": m.group(1).strip(), "partido": m.group(2).upper(), "uf": m.group(3),
                    "orgao": t.get("siglaOrgao") or "", "data": t.get("dataHora") or ""}
    return None


# ------------------------------------------------------------------ Senado
SENADO_API = "https://legis.senado.leg.br/dadosabertos"
DATA_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def xml_para_dict(el):
    filhos = list(el)
    if not filhos:
        return (el.text or "").strip()
    d = {}
    for f in filhos:
        d.setdefault(_sem_ns(f.tag), []).append(xml_para_dict(f))
    return {k: v[0] if len(v) == 1 else v for k, v in d.items()}


def senado_get(caminho):
    """Lê a API do Senado (JSON ou XML) e devolve dicionários/listas."""
    bruto = http_get(SENADO_API + caminho, accept="application/json").decode("utf-8", "replace").strip()
    if bruto.startswith(("{", "[")):
        return json.loads(bruto)
    return xml_para_dict(ET.fromstring(bruto))


def percorrer(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from percorrer(v)
    elif isinstance(o, list):
        for v in o:
            yield from percorrer(v)


def eventos_senado(dados):
    """Acha os andamentos em qualquer formato: dicionários com uma data e uma descrição."""
    vistos, saida = set(), []
    for d in percorrer(dados):
        data = next((str(v) for k, v in d.items() if isinstance(v, str) and "data" in k.lower() and DATA_RE.match(v)), "")
        texto = next((v for k, v in d.items() if isinstance(v, str) and len(v) > 8 and
                      re.search(r"descri|texto|acao|situac", k, re.I) and not DATA_RE.match(v)), "")
        if not data or not texto:
            continue
        orgao = next((v for k, v in d.items() if isinstance(v, str) and re.search(r"sigla.*(colegiado|orgao|local)|^sigla$", k, re.I)), "")
        for v in d.values():
            if isinstance(v, dict) and not orgao:
                orgao = next((x for k, x in v.items() if isinstance(x, str) and k.lower().startswith("sigla")), "")
        chave_ev = (data[:16], texto[:120])
        if chave_ev not in vistos:
            vistos.add(chave_ev)
            saida.append({"data": data[:19], "orgao": orgao, "texto": re.sub(r"\s+", " ", texto)[:300]})
    saida.sort(key=lambda e: e["data"], reverse=True)
    return saida


def senado_status(identificacao, anterior):
    """Situação do projeto no Senado. Desde 2019 o número é o mesmo nas duas casas."""
    m = re.match(r"\s*([A-Za-z]+)\s+(\d+)/(\d{4})", identificacao or "")
    if not m:
        return None
    sigla, numero, ano = m.group(1).upper(), m.group(2), m.group(3)
    ids = dict(anterior.get("ids") or {}) if anterior else {}
    if not ids:
        q = urllib.parse.urlencode({"sigla": sigla, "numero": numero, "ano": ano})
        for caminho in ("/processo?" + q, "/materia/pesquisa/lista?" + q):
            try:
                r = senado_get(caminho)
            except Exception:
                continue
            for d in percorrer(r):
                pid = d.get("id") or d.get("idProcesso")
                cod = d.get("codigoMateria") or d.get("CodigoMateria")
                if pid or cod:
                    ids = {"processo": pid, "materia": cod}
                    break
            if ids:
                break
    if not ids:
        return {"ids": {}, "eventos": [], "assinatura": "", "link": ""}
    eventos = []
    for caminho in (["/processo/%s" % ids["processo"]] if ids.get("processo") else []) + \
                   (["/materia/movimentacoes/%s" % ids["materia"]] if ids.get("materia") else []):
        try:
            eventos = eventos_senado(senado_get(caminho))
        except Exception as e:
            log("Senado indisponível para %s: %s" % (identificacao, e))
        if eventos:
            break
    link = ("https://www25.senado.leg.br/web/atividade/materias/-/materia/%s" % ids["materia"]) if ids.get("materia") else \
        "https://www25.senado.leg.br/web/atividade/materias?p_p_id=materia&sigla=%s&numero=%s&ano=%s" % (sigla, numero, ano)
    assinatura = hashlib.sha1(json.dumps(eventos[:5], ensure_ascii=False).encode()).hexdigest() if eventos else ""
    return {"ids": ids, "eventos": eventos[:12], "assinatura": assinatura, "link": link}


def chave(dep, p):
    return "%s|%s" % (dep["nome"], ("camara:%s" % p["id"]) if p.get("tipo") == "camara" else p.get("url"))


def identificar(dep):
    """Acha o deputado na base de dados sozinho, pelo nome (sem precisar de configuração)."""
    if dep.get("id"):
        return
    try:
        achados = buscar_deputado(dep["nome"])
    except Exception as e:
        log("ERRO ao procurar %s: %s" % (dep["nome"], e))
        return
    if achados:
        alvo = norm(dep["nome"])
        dep["id"] = next((d["id"] for d in achados if norm(d.get("nome")) == alvo), achados[0]["id"])
        log("%s identificado (id %s)" % (dep["nome"], dep["id"]))


def completar_perfil(dep):
    """Partido e estado (UF) atuais, para mostrar no perfil. Uma vez por semana."""
    if not dep.get("id") or (dep.get("perfil_em", "") > (datetime.now() - timedelta(days=7)).isoformat()):
        return
    try:
        st = (http_json("%s/deputados/%s" % (CAMARA_API, dep["id"])).get("dados") or {}).get("ultimoStatus") or {}
        dep["partido"], dep["uf"] = st.get("siglaPartido") or dep.get("partido", ""), st.get("siglaUf") or dep.get("uf", "")
        dep["perfil_em"] = agora_iso()
    except Exception as e:
        log("ERRO no perfil de %s: %s" % (dep["nome"], e))


def resolver_linha(linha):
    """'PL 1234/2023 ; apelido ; palavra, palavra'  ou  'https://... ; apelido ; palavras'"""
    partes = [x.strip() for x in linha.split(";")]
    ident, apelido = partes[0], partes[1] if len(partes) > 1 else ""
    chaves = lista(partes[2]) if len(partes) > 2 else []
    if ident.lower().startswith("http"):
        return {"tipo": "pagina", "url": ident, "identificacao": apelido or ident, "apelido": apelido, "palavras_chave": chaves}
    pid, ok, ementa = resolver_camara(ident)
    return {"tipo": "camara", "id": pid, "identificacao": ok, "apelido": apelido, "palavras_chave": chaves, "ementa": ementa}


def config_para_tela():
    cfg = carregar_config()
    saida = []
    for d in cfg["deputados"]:
        linhas = []
        for p in d["projetos"]:
            if p.get("automatico") and not (p.get("apelido") or p.get("palavras_chave")):
                continue
            linhas.append(" ; ".join([p.get("url") if p.get("tipo") == "pagina" else p.get("identificacao", ""),
                                      p.get("apelido", ""), ", ".join(p.get("palavras_chave", []))]).rstrip(" ;"))
        saida.append({"nome": d["nome"], "temas": ", ".join(d.get("temas", [])), "cidades": ", ".join(d.get("cidades", [])),
                      "projetos": "\n".join(linhas)})
    ch = cfg.get("transparencia_chave") or ""
    return {"deputados": saida, "alertas": cfg.get("alertas", PADRAO["alertas"]),
            "sem_relacao": cfg.get("sem_relacao", []), "equipe": ", ".join(cfg.get("equipe", [])),
            "transparencia_chave": ("•" * 8 + ch[-4:]) if ch else "", "datas": "\n".join(cfg.get("datas", [])),
            "tem_senha": bool(cfg.get("senha")), "metas": dict(PADRAO["metas"], **(cfg.get("metas") or {}))}


def salvar_config_da_tela(dados):
    with TRAVA_CFG:
        return _salvar_config(dados)


def _salvar_config(dados):
    cfg = carregar_config()
    erros = []
    for i, novo in enumerate(dados.get("deputados", [])[: len(cfg["deputados"])]):
        dep = cfg["deputados"][i]
        dep["temas"] = lista(novo.get("temas", ""))
        if "cidades" in novo:
            dep["cidades"] = lista(novo.get("cidades", ""))[:12]
        listados = []
        for linha in str(novo.get("projetos", "")).splitlines():
            if not linha.strip():
                continue
            try:
                listados.append(resolver_linha(linha))
            except Exception as e:
                erros.append("%s: %s" % (linha.split(";")[0].strip(), e))
        chave_de = lambda p: ("c", p.get("id")) if p.get("tipo") == "camara" else ("u", p.get("url"))
        por_chave = {chave_de(p): p for p in listados}
        mantidos = []
        for p in dep["projetos"]:
            k = chave_de(p)
            if k in por_chave:
                p.update(apelido=por_chave[k]["apelido"], palavras_chave=por_chave[k]["palavras_chave"])
                del por_chave[k]
                mantidos.append(p)
            elif p.get("automatico"):
                p.update(apelido="", palavras_chave=[])
                mantidos.append(p)
        dep["projetos"] = mantidos + list(por_chave.values())
    al = dados.get("alertas")
    if isinstance(al, dict):
        hora = lambda v, p: v if re.match(r"^\d{2}:\d{2}$", str(v)) else p
        cfg["alertas"] = {"silencio": bool(al.get("silencio")), "som": bool(al.get("som")),
                          "silencio_de": hora(al.get("silencio_de"), "22:00"), "silencio_ate": hora(al.get("silencio_ate"), "07:00")}
    if "equipe" in dados:
        cfg["equipe"] = lista(str(dados.get("equipe") or ""))[:20]
    if isinstance(dados.get("metas"), dict):
        cfg["metas"] = {k: max(0, min(1000, int(float(dados["metas"].get(k) or 0)))) for k in PADRAO["metas"]}
    if "datas" in dados:
        cfg["datas"] = [l.strip()[:140] for l in str(dados.get("datas") or "").splitlines() if re.match(r"\s*\d{1,2}/\d{1,2}", l)][:100]
    ch = str(dados.get("transparencia_chave") or "").strip()
    if "transparencia_chave" in dados and "•" not in ch:  # "••••1234" = a chave já guardada, sem mudança
        cfg["transparencia_chave"] = ch
    if isinstance(dados.get("sem_relacao"), list):  # o usuário pode desfazer correções
        cfg["sem_relacao"] = [b for b in dados["sem_relacao"] if isinstance(b, dict)]
    gravar_json(CONFIG, cfg)
    return erros


def importar_config(dados):
    """Junta as configurações exportadas de outro computador com as deste."""
    if not isinstance(dados, dict) or not isinstance(dados.get("deputados"), list):
        raise ValueError("arquivo não parece ser de configurações do monitor")
    with TRAVA_CFG:
        cfg = carregar_config()
        chave_de = lambda p: ("c", p.get("id")) if p.get("tipo") == "camara" else ("u", p.get("url"))
        resumo = []
        for novo in dados["deputados"]:
            dep = next((d for d in cfg["deputados"] if norm(d["nome"]) == norm(novo.get("nome"))), None)
            if not dep:
                continue
            dep["temas"] = [str(t) for t in novo.get("temas", []) if str(t).strip()] or dep.get("temas", [])
            dep["cidades"] = [str(t) for t in novo.get("cidades", []) if str(t).strip()] or dep.get("cidades", [])
            dep["id"] = dep.get("id") or novo.get("id")
            existentes = {chave_de(p): p for p in dep["projetos"]}
            n = 0
            for p in novo.get("projetos", []):
                if not isinstance(p, dict) or p.get("tipo") not in ("camara", "pagina"):
                    continue
                k = chave_de(p)
                if k in existentes:
                    if p.get("apelido") or p.get("palavras_chave"):
                        existentes[k].update(apelido=p.get("apelido", ""), palavras_chave=p.get("palavras_chave", []))
                        n += 1
                elif not p.get("automatico"):
                    dep["projetos"].append(p)
                    n += 1
            pl = lambda q, um, varios: "%d %s" % (q, um if q == 1 else varios)
            resumo.append("%s: %s, %s" % (dep["nome"], pl(len(dep["temas"]), "tema", "temas"),
                                          pl(n, "projeto ajustado", "projetos ajustados")))
        if isinstance(dados.get("alertas"), dict):
            cfg["alertas"] = dict(cfg.get("alertas", {}), **dados["alertas"])
        if isinstance(dados.get("datas"), list):
            cfg["datas"] = list(dict.fromkeys(cfg.get("datas", []) + [str(x) for x in dados["datas"]]))[:100]
        if isinstance(dados.get("equipe"), list) and dados["equipe"]:
            cfg["equipe"] = [str(x) for x in dados["equipe"]][:20]
        if dados.get("transparencia_chave") and not cfg.get("transparencia_chave"):
            cfg["transparencia_chave"] = str(dados["transparencia_chave"])
        vistos = {(b.get("deputado"), b.get("projeto"), b.get("motivo")) for b in cfg.get("sem_relacao", [])}
        for b in dados.get("sem_relacao", []):
            if isinstance(b, dict) and (b.get("deputado"), b.get("projeto"), b.get("motivo")) not in vistos:
                cfg.setdefault("sem_relacao", []).append(b)
        gravar_json(CONFIG, cfg)
    return resumo


def marcar(dados):
    """Comentado / Ignorar / Não tem relação / Desfazer, feito no painel."""
    acao, ch = dados.get("acao"), str(dados.get("chave") or "")
    if acao == "sem_relacao":
        b = {"deputado": dados.get("deputado"), "projeto": dados.get("projeto"), "motivo": dados.get("motivo") or "",
             "titulo": dados.get("titulo") or "", "quando": agora_iso()}
        with TRAVA_CFG:
            cfg = carregar_config()
            cfg.setdefault("sem_relacao", []).append(b)
            gravar_json(CONFIG, cfg)
    with TRAVA:
        e = ler_json(ESTADO, {})
        marcas = e.setdefault("marcas", {})
        boa = e.setdefault("pautas_boas", {}).get(ch)
        r_atual = next((r for r in e.get("ranking", []) if r.get("chave") == ch), None)
        titulo_r = (r_atual or {}).get("titulo") or dados.get("titulo") or ""
        anterior = (marcas.get(ch) or {}).get("acao")
        if anterior in ("comentado", "ignorar") and acao in ("comentado", "ignorar", "desfazer"):
            aprender(e, titulo_r, (r_atual or {}).get("assuntos"), anterior, -1)  # troca de ideia: desconta a anterior
        if acao in ("comentado", "ignorar"):
            aprender(e, titulo_r, (r_atual or {}).get("assuntos"), acao, 1)
        if acao in ("comentado", "ignorar"):
            marcas[ch] = {"acao": acao, "quando": agora_iso(), "titulo": dados.get("titulo") or ""}
            if boa is not None:
                boa["acao"], boa["acao_em"] = acao, agora_iso()
        elif acao == "desfazer":
            marcas.pop(ch, None)
            if boa is not None:
                boa.pop("acao", None)
                boa.pop("acao_em", None)
        elif acao == "sem_relacao":  # tira a ligação já, sem esperar a próxima verificação
            for r in e.get("ranking", []):
                t = r.get("deputados", {}).get(dados.get("deputado"))
                if r.get("chave") != ch or not t:
                    continue
                t["projetos"] = [p for p in t["projetos"] if p.get("identificacao") != dados.get("projeto")]
                if not t["projetos"]:
                    t["nota"] = max(0, t["nota"] - 20)
                    t["motivos"] = [m for m in t["motivos"] if m != "ligada a projeto"] or ["em alta, fora dos temas"]
                r["max"] = max([v["nota"] for v in r["deputados"].values()] or [0])
        limite = (datetime.now() - timedelta(days=7)).isoformat()
        for k in [k for k, v in marcas.items() if v.get("quando", "") < limite]:
            del marcas[k]
        gravar_json(ESTADO, e)
    if acao in ("comentado", "ignorar", "desfazer"):
        try:
            marcar_historico(ch, acao)
        except Exception as ex:
            log("ERRO ao marcar no histórico: %s" % ex)
    return True


def definir_responsavel(dados):
    """Quem da equipe vai comentar a notícia (nome vazio = ninguém)."""
    ch, nome = str(dados.get("chave") or ""), str(dados.get("nome") or "").strip()[:60]
    with TRAVA:
        e = ler_json(ESTADO, {})
        resp = e.setdefault("responsaveis", {})
        if nome:
            resp[ch] = {"nome": nome, "quando": agora_iso(), "titulo": str(dados.get("titulo") or "")[:300]}
        else:
            resp.pop(ch, None)
        limite = (datetime.now() - timedelta(days=10)).isoformat()
        for k in [k for k, v in resp.items() if v.get("quando", "") < limite]:
            del resp[k]
        gravar_json(ESTADO, e)


def verificar_projetos(cfg, estado):
    est = estado.setdefault("projetos", {})
    hoje = datetime.now().strftime("%Y-%m-%d")
    buscas_senado = 0
    buscas_hist = 0  # limita as consultas de histórico por verificação (o resto vem nas próximas)
    for dep in cfg["deputados"]:
        identificar(dep)
        completar_perfil(dep)
        descobrir(cfg, estado, dep)
        andaram = 0
        for p in dep["projetos"]:
            k = chave(dep, p)
            ant = est.get(k)
            # arquivados / já virou lei: basta conferir uma vez por dia
            if ant and re.search(r"arquivad|transformad", norm(ant.get("situacao", ""))) and ant.get("verificado_em", "")[:10] == hoje:
                continue
            try:
                s = situacao(p)
            except Exception as e:
                log("ERRO ao consultar %s: %s" % (p.get("identificacao") or p.get("url"), e))
                continue
            if s.get("ementa"):
                p["ementa"] = s["ementa"]
            mudou = ant is not None and ant.get("assinatura") != s["assinatura"]
            novidade = ""
            if mudou and p.get("tipo") != "camara":
                antigas = set((ant.get("texto") or "").split("\n"))
                novas = [l for l in s["texto"].split("\n") if l not in antigas][:4]
                novidade = " · ".join(x[:150] for x in novas)
                s["tramitacao"] = novidade or "Página do projeto atualizada"
            hist = {k2: (ant or {}).get(k2) for k2 in ("historico", "etapa", "arquivado", "virou_lei", "relator") if (ant or {}).get(k2) is not None}
            if p.get("tipo") == "camara" and (mudou or "historico" not in hist) and buscas_hist < 40:
                buscas_hist += 1
                try:
                    trams = tramitacoes(p["id"])
                    hist = dict(etapa(trams, s.get("situacao", "")), historico=historico_de(trams))
                    rel = relator_de(trams)
                    if rel:
                        hist["relator"] = rel
                except Exception as e:
                    log("ERRO no histórico de %s: %s" % (p.get("identificacao"), e))
            est[k] = dict(s, **hist)
            est[k].update(deputado=dep["nome"], identificacao=p.get("identificacao") or p.get("apelido") or p.get("url"),
                          apelido=p.get("apelido", ""), verificado_em=agora_iso(),
                          mudou_em=agora_iso() if mudou else (ant or {}).get("mudou_em", ""))
            if p.get("tipo") == "camara":
                est[k]["pid"] = p["id"]
            # chegou ao Senado: passa a acompanhar lá também
            sen_ant = (ant or {}).get("senado")
            if p.get("tipo") == "camara" and (est[k].get("etapa", 0) >= 3 or "senado" in norm(s.get("situacao"))) \
                    and buscas_senado < 25:
                buscas_senado += 1
                try:
                    sen = senado_status(est[k]["identificacao"], sen_ant)
                except Exception as e:
                    sen = sen_ant
                    log("ERRO no Senado (%s): %s" % (est[k]["identificacao"], e))
                if sen:
                    est[k]["senado"] = sen
                    ult = (sen.get("eventos") or [{}])[0]
                    if re.search(r"sancao|sancionad|transformad[oa] (em|na) (lei|norma)|norma juridica", norm(ult.get("texto"))):
                        est[k]["etapa"] = 4
                    if sen_ant and sen_ant.get("assinatura") and sen.get("assinatura") and sen["assinatura"] != sen_ant["assinatura"]:
                        est[k]["mudou_em"] = agora_iso()
                        andaram += 1
                        notificar(cfg, estado, "andou", dep["nome"],
                                  "Projeto andou no Senado: %s%s" % (est[k]["identificacao"], " (%s)" % p["apelido"] if p.get("apelido") else ""),
                                  " · ".join(x for x in [ult.get("texto"), ult.get("orgao") and "Órgão: " + ult["orgao"]] if x)[:500],
                                  sen.get("link") or "")
            elif sen_ant:
                est[k]["senado"] = sen_ant
            if mudou:
                andaram += 1
                partes = [x for x in [s["tramitacao"], s["situacao"] and "Situação: " + s["situacao"],
                                      s["orgao"] and "Órgão: " + s["orgao"], s["despacho"]] if x]
                notificar(cfg, estado, "andou", dep["nome"],
                          "Projeto andou: %s%s" % (est[k]["identificacao"], " (%s)" % p["apelido"] if p.get("apelido") else ""),
                          " · ".join(partes)[:500], s["link"])
        log("%s: %d projetos verificados, %d andaram" % (dep["nome"], len(dep["projetos"]), andaram))
    juntar_config(cfg)


def verificar_comissoes(cfg, estado):
    """Comissões e órgãos de que cada um faz parte hoje (titular, suplente, presidente...). Uma vez por dia."""
    hoje = datetime.now().strftime("%Y-%m-%d")
    if estado.get("comissoes_em", "")[:10] == hoje:
        return
    com = {}
    for dep in cfg["deputados"]:
        if not dep.get("id"):
            continue
        itens = paginas("%s/deputados/%s/orgaos?%s" % (CAMARA_API, dep["id"], urllib.parse.urlencode(
            {"dataInicio": hoje, "ordem": "ASC", "ordenarPor": "dataInicio", "itens": 100})), 3)
        vistos = {}
        for o in itens:
            if (o.get("dataFim") or "9999")[:10] < hoje or not o.get("idOrgao"):
                continue
            cargo = o.get("titulo") or ""
            atual = vistos.get(o["idOrgao"])
            if atual and "titular" not in norm(atual["cargo"]) and "president" not in norm(atual["cargo"]):
                atual["cargo"] = cargo or atual["cargo"]
                continue
            if not atual:
                vistos[o["idOrgao"]] = {"id": o["idOrgao"], "sigla": o.get("siglaOrgao") or "", "cargo": cargo,
                                        "nome": o.get("nomePublicacao") or o.get("nomeOrgao") or ""}
        com[dep["nome"]] = sorted(vistos.values(), key=lambda x: (0 if "president" in norm(x["cargo"]) else
                                                                    1 if "titular" in norm(x["cargo"]) else 2, x["sigla"]))
    estado["comissoes"] = com
    estado["comissoes_em"] = agora_iso()
    log("Comissões: " + ", ".join("%s %d" % (k, len(v)) for k, v in com.items()))


def ident_pauta(prop):
    prop = prop or {}
    if prop.get("siglaTipo") and prop.get("numero"):
        return "%s %s/%s" % (prop["siglaTipo"], prop["numero"], prop.get("ano") or "")
    return ""


def verificar_agenda(cfg, estado):
    """Pauta da semana: projetos deles na pauta, relatorias deles em pauta e reuniões das comissões de que fazem parte."""
    agora = datetime.now()
    if estado.get("agenda_em", "") > (agora - timedelta(hours=6)).isoformat():
        return
    meus = {}
    for dep in cfg["deputados"]:
        for p in dep["projetos"]:
            if p.get("tipo") == "camara" and p.get("id"):
                meus.setdefault(p["id"], []).append((dep["nome"], p))
    ids_dep = {d["id"]: d["nome"] for d in cfg["deputados"] if d.get("id")}
    if not meus and not ids_dep:
        return
    minhas_com = {}  # id do órgão -> [(deputado, cargo)]
    for nome, lista_c in estado.get("comissoes", {}).items():
        for c in lista_c:
            minhas_com.setdefault(c["id"], []).append((nome, c["cargo"]))
    url = "%s/eventos?%s" % (CAMARA_API, urllib.parse.urlencode({
        "dataInicio": agora.strftime("%Y-%m-%d"), "dataFim": (agora + timedelta(days=7)).strftime("%Y-%m-%d"),
        "itens": 100, "ordem": "ASC", "ordenarPor": "dataHoraInicio"}))
    eventos = paginas(url, 10)
    agenda, relatorias, reunioes, consultas = [], [], [], 0
    for ev in eventos:
        if "cancelad" in norm(ev.get("situacao")):
            continue
        orgao = ", ".join(o.get("sigla") or "" for o in ev.get("orgaos", []) if o.get("sigla")) or "Câmara"
        nome_org = ", ".join(o.get("nome") or "" for o in ev.get("orgaos", []) if o.get("nome"))
        link = "https://www.camara.leg.br/evento-legislativo/%s" % ev["id"]
        membros = [x for o in ev.get("orgaos", []) for x in minhas_com.get(o.get("id"), [])]
        pauta = []
        if "deliberativ" in norm(ev.get("descricaoTipo")) and consultas < 200:
            consultas += 1
            try:
                pauta = http_json("%s/eventos/%s/pauta" % (CAMARA_API, ev["id"])).get("dados", [])
            except Exception as e:
                log("ERRO na pauta do evento %s: %s" % (ev.get("id"), e))
        base = {"evento": ev["id"], "data": ev.get("dataHoraInicio") or "", "orgao": orgao, "nome_orgao": nome_org,
                "tipo": ev.get("descricaoTipo") or "", "situacao": ev.get("situacao") or "",
                "local": (ev.get("localCamara") or {}).get("nome") or "", "link": link}
        if membros:
            for nome in sorted({m[0] for m in membros}):
                reunioes.append(dict(base, deputado=nome, cargo=next(c for n, c in membros if n == nome),
                                     descricao=(ev.get("descricao") or "")[:300], itens=len(pauta)))
        for it in pauta:
            prop = it.get("proposicao_") or {}
            ids = {prop.get("id"), (it.get("proposicaoRelacionada_") or {}).get("id")}
            for pid in ids & set(meus):
                for nome, p in meus[pid]:
                    agenda.append(dict(base, pid=pid, deputado=nome, identificacao=p.get("identificacao"),
                                       apelido=p.get("apelido", ""), ementa=p.get("ementa", ""),
                                       relator=(it.get("relator") or {}).get("nome") or "", relator_id=(it.get("relator") or {}).get("id"), item=it.get("situacaoItem") or ""))
            rel = it.get("relator") or {}
            nome_rel = ids_dep.get(rel.get("id")) or next((n for n in ids_dep.values() if rel.get("nome") and norm(n) in norm(rel.get("nome"))), None)
            if nome_rel and prop.get("id"):
                relatorias.append(dict(base, pid=prop["id"], deputado=nome_rel, identificacao=ident_pauta(prop) or str(prop["id"]),
                                       ementa=(prop.get("ementa") or "")[:400], item=it.get("situacaoItem") or "",
                                       link_prop=link_camara(prop["id"])))
    for a in agenda:  # o relator que aparece na pauta é o mais atual
        p_est = estado.get("projetos", {}).get("%s|camara:%s" % (a["deputado"], a["pid"]))
        if p_est is not None and a.get("relator"):
            velho = p_est.get("relator") or {}
            mesmo = norm(a["relator"]) in norm(velho.get("nome")) or norm(velho.get("nome") or "-") in norm(a["relator"])
            p_est["relator"] = dict(velho if mesmo else {}, nome=a["relator"] if not mesmo or len(a["relator"]) >= len(velho.get("nome") or "") else velho["nome"],
                                    orgao=a["orgao"], data=a["data"], fonte="pauta", **({"id": a["relator_id"]} if a.get("relator_id") else {}))
    agenda.sort(key=lambda a: a["data"])
    relatorias.sort(key=lambda a: a["data"])
    reunioes.sort(key=lambda a: a["data"])
    avisadas = estado.setdefault("agenda_avisadas", {})

    def quando(d):
        try:
            return datetime.fromisoformat(d).strftime("%d/%m às %Hh%M")
        except Exception:
            return d
    for a in agenda:
        k = "%s|%s|%s" % (a["evento"], a["pid"], a["deputado"])
        if k in avisadas:
            continue
        avisadas[k] = agora_iso()
        notificar(cfg, estado, "agenda", a["deputado"], "Na pauta: %s%s" % (a["identificacao"], " (%s)" % a["apelido"] if a["apelido"] else ""),
                  "%s · %s · %s%s" % (quando(a["data"]), a["orgao"], a["tipo"], " · Relator: " + a["relator"] if a["relator"] else ""), a["link"])
    for a in relatorias:
        k = "rel|%s|%s|%s" % (a["evento"], a["pid"], a["deputado"])
        if k in avisadas:
            continue
        avisadas[k] = agora_iso()
        notificar(cfg, estado, "relatoria", a["deputado"], "Relatoria em pauta: %s" % a["identificacao"],
                  "%s é %s · %s · %s · %s" % (a["deputado"].split()[0], "relatora" if "marussa" in norm(a["deputado"]) else "relator",
                                              quando(a["data"]), a["orgao"], a["ementa"][:200]), a["link"])
    limite = (agora - timedelta(days=30)).isoformat()
    for k in [k for k, v in avisadas.items() if v < limite]:
        del avisadas[k]
    hist = estado.setdefault("relatorias_hist", {})  # relatorias já vistas em pauta (para o relatório do mês)
    for a in relatorias:
        hist["%s|%s" % (a["pid"], a["deputado"])] = {k: a[k] for k in ("pid", "deputado", "identificacao", "ementa", "orgao", "data", "link_prop")}
    limite180 = (agora - timedelta(days=180)).isoformat()
    for k in [k for k, v in hist.items() if v.get("data", "") < limite180]:
        del hist[k]
    estado["agenda"] = agenda
    estado["relatorias"] = relatorias
    estado["reunioes"] = reunioes[:80]
    estado["agenda_em"] = agora_iso()
    log("Agenda: %d eventos, %d pautas olhadas, %d itens dos projetos, %d relatorias, %d reuniões nas comissões deles"
        % (len(eventos), consultas, len(agenda), len(relatorias), len(reunioes)))


def paginas(url, limite=10):
    saida, n = [], 0
    while url and n < limite:
        r = http_json(url)
        saida += r.get("dados", [])
        url = next((l["href"] for l in r.get("links", []) if l.get("rel") == "next"), None)
        n += 1
    return saida


def link_votacao(v):
    ev = re.search(r"/eventos/(\d+)", v.get("uriEvento") or "")
    if ev:
        return "https://www.camara.leg.br/evento-legislativo/%s" % ev.group(1)
    pr = re.search(r"/proposicoes/(\d+)", v.get("uriProposicaoObjeto") or "")
    return link_camara(pr.group(1)) if pr else ""


def verificar_mandato(cfg, estado):
    """Votações nominais no plenário (como cada um votou), discursos e participação. A cada 6 horas."""
    agora = datetime.now()
    if estado.get("mandato_em", "") > (agora - timedelta(hours=6)).isoformat():
        return
    deps = {d["id"]: d["nome"] for d in cfg["deputados"] if d.get("id")}
    if not deps:
        return
    partido_de = {d["id"]: d.get("partido") or "" for d in cfg["deputados"] if d.get("id")}
    resumo_v = estado.setdefault("votacoes_resumo", {})  # quem votou em cada votação, por partido e estado (comparativo)
    # --- votações
    feitas = estado.setdefault("votacoes_vistas", {})
    votos = estado.setdefault("votos", [])
    inicio = (agora - timedelta(days=30)).strftime("%Y-%m-%d")
    lista_v = paginas("%s/votacoes?%s" % (CAMARA_API, urllib.parse.urlencode({
        "dataInicio": inicio, "dataFim": agora.strftime("%Y-%m-%d"), "ordem": "DESC",
        "ordenarPor": "dataHoraRegistro", "itens": 200})), 5)
    primeira_vez = not feitas
    consultas = 0
    for v in lista_v:
        if (v.get("siglaOrgao") or "").upper() != "PLEN" or v["id"] in feitas:
            continue
        if consultas >= 60:
            break
        consultas += 1
        try:
            registros = http_json("%s/votacoes/%s/votos" % (CAMARA_API, v["id"])).get("dados", [])
        except Exception as e:
            log("ERRO nos votos da votação %s: %s" % (v["id"], e))
            continue
        feitas[v["id"]] = (v.get("dataHoraRegistro") or v.get("data") or agora_iso())[:19]
        if not registros:
            continue  # votação simbólica: não tem voto por deputado
        por_id = {(r.get("deputado_") or {}).get("id"): r.get("tipoVoto") or "" for r in registros}
        por_partido, por_uf, escolhas = {}, {}, {}
        for r in registros:
            dd = r.get("deputado_") or {}
            sp, uf = dd.get("siglaPartido") or "", dd.get("siglaUf") or ""
            por_partido[sp] = por_partido.get(sp, 0) + 1
            por_uf[uf] = por_uf.get(uf, 0) + 1
            if r.get("tipoVoto") in ("Sim", "Não"):
                escolhas.setdefault(sp, {}).setdefault(r["tipoVoto"], 0)
                escolhas[sp][r["tipoVoto"]] += 1
        resumo_v[v["id"]] = {"data": feitas[v["id"]], "n": len(registros), "partido": por_partido, "uf": por_uf}
        for did, nome in deps.items():
            voto = por_id.get(did) or "Não votou"
            esc = escolhas.get(partido_de.get(did), {})
            empate = len(esc) == 2 and len(set(esc.values())) == 1
            maioria = max(esc, key=esc.get) if sum(esc.values()) >= 3 and not empate else ""  # como a maioria do partido votou
            item = {"votacao": v["id"], "deputado": nome, "voto": voto, "data": feitas[v["id"]], "maioria_partido": maioria,
                    "descricao": (v.get("descricao") or "")[:400], "proposicao": v.get("proposicaoObjeto") or "",
                    "aprovacao": v.get("aprovacao"),
                    "link": link_votacao(v)}
            votos.append(item)
            if not primeira_vez:
                notificar(cfg, estado, "voto", nome, "%s %s%s" % (nome.split()[0], "não votou" if voto == "Não votou" else "votou " + voto,
                          " · " + item["proposicao"] if item["proposicao"] else ""), item["descricao"][:300], item["link"])
    limite = (agora - timedelta(days=60)).isoformat()
    estado["votos"] = sorted([x for x in votos if x["data"] >= limite], key=lambda x: x["data"], reverse=True)[:400]
    for k in [k for k, d in feitas.items() if d < limite]:
        del feitas[k]
    for k in [k for k, d in resumo_v.items() if d.get("data", "") < limite]:
        del resumo_v[k]
    # --- discursos (junta com os já guardados: o relatório do mês precisa do mês inteiro)
    disc = []
    for did, nome in deps.items():
        try:
            for d in paginas("%s/deputados/%s/discursos?%s" % (CAMARA_API, did, urllib.parse.urlencode({
                    "dataInicio": inicio, "dataFim": agora.strftime("%Y-%m-%d"), "ordenarPor": "dataHoraInicio",
                    "ordem": "DESC", "itens": 100})), 2):
                disc.append({"deputado": nome, "data": (d.get("dataHoraInicio") or "")[:19], "tipo": d.get("tipoDiscurso") or "",
                             "fase": (d.get("faseEvento") or {}).get("titulo") or "",
                             "sumario": (d.get("sumario") or d.get("transcricao") or "").strip()[:500],
                             "frases": frases_de(d.get("transcricao") or "", d.get("keywords") or ""),
                             "palavras": (d.get("keywords") or "")[:200], "link": d.get("urlTexto") or d.get("urlVideo") or ""})
        except Exception as e:
            log("ERRO nos discursos de %s: %s" % (nome, e))
    junto = {}
    for d in estado.get("discursos", []) + disc:
        velho = junto.get((d["deputado"], d["data"]))
        if velho and velho.get("frases") and not d.get("frases"):
            d["frases"] = velho["frases"]
        junto[(d["deputado"], d["data"])] = d
    limite75 = (agora - timedelta(days=75)).isoformat()
    estado["discursos"] = sorted([d for d in junto.values() if d["data"] >= limite75], key=lambda x: x["data"], reverse=True)[:200]
    # --- lista de parlamentares (para saber quem mais aparece nas notícias)
    if estado.get("parlamentares_em", "")[:10] != agora.strftime("%Y-%m-%d"):
        try:
            todos = paginas("%s/deputados?%s" % (CAMARA_API, urllib.parse.urlencode({"ordem": "ASC", "ordenarPor": "nome", "itens": 1000})), 3)
            bp, bu = {}, {}
            for d in todos:
                bp[d.get("siglaPartido") or ""] = bp.get(d.get("siglaPartido") or "", 0) + 1
                bu[d.get("siglaUf") or ""] = bu.get(d.get("siglaUf") or "", 0) + 1
            estado["bancadas"] = {"total": len(todos), "partido": bp, "uf": bu}
            estado["parlamentares"] = [{"nome": d.get("nome"), "id": d.get("id"), "partido": d.get("siglaPartido") or "", "uf": d.get("siglaUf") or ""}
                                       for d in todos if d.get("nome") and d.get("id") not in deps]
            estado["parlamentares_em"] = agora_iso()
        except Exception as e:
            log("ERRO na lista de deputados: %s" % e)
    estado["mandato_em"] = agora_iso()
    log("Mandato: %d votações novas olhadas, %d votos guardados, %d discursos" % (consultas, len(estado["votos"]), len(disc)))


def participacao(estado, nomes, dias=30):
    """Das votações nominais no plenário, em quantas cada um registrou voto."""
    limite = (datetime.now() - timedelta(days=dias)).isoformat()
    saida = {}
    for n in nomes:
        vs = [v for v in estado.get("votos", []) if v["deputado"] == n and v["data"] >= limite]
        saida[n] = {"total": len(vs), "votou": sum(1 for v in vs if v["voto"] not in ("Não votou", "")),
                    "sim": sum(1 for v in vs if v["voto"] == "Sim"), "nao": sum(1 for v in vs if v["voto"] == "Não")}
    return saida


def contar_proposicoes(filtros):
    """Total de proposições de um filtro, lido do link da última página (com 1 item por página)."""
    q = urllib.parse.urlencode(dict(filtros, itens=1, ordem="ASC", ordenarPor="id"))
    r = http_json("%s/proposicoes?%s" % (CAMARA_API, q))
    ult = next((l["href"] for l in r.get("links", []) if l.get("rel") == "last"), "")
    m = re.search(r"[?&]pagina=(\d+)", ult)
    return int(m.group(1)) if m else len(r.get("dados", []))


def verificar_comparativo(cfg, estado):
    """Projetos apresentados nos últimos 12 meses: cada um x média por deputado do partido, do estado e da Câmara. Uma vez por semana."""
    agora = datetime.now()
    if estado.get("comparativo_em", "") > (agora - timedelta(days=7)).isoformat():
        return
    ban = estado.get("bancadas")
    if not ban:
        return  # precisa da lista de deputados (vem com o mandato)
    base = {"siglaTipo": ",".join(TIPOS_AUTO), "dataApresentacaoInicio": (agora - timedelta(days=365)).strftime("%Y-%m-%d"),
            "dataApresentacaoFim": agora.strftime("%Y-%m-%d")}
    comp = {"camara": contar_proposicoes(base) / max(1, ban["total"]), "partido": {}, "uf": {}, "deputados": {}}
    for dep in cfg["deputados"]:
        if not dep.get("id"):
            continue
        comp["deputados"][dep["nome"]] = contar_proposicoes(dict(base, idDeputadoAutor=dep["id"]))
        sp, uf = dep.get("partido"), dep.get("uf")
        if sp and sp not in comp["partido"]:
            comp["partido"][sp] = contar_proposicoes(dict(base, siglaPartidoAutor=sp)) / max(1, ban["partido"].get(sp, 1))
        if uf and uf not in comp["uf"]:
            comp["uf"][uf] = contar_proposicoes(dict(base, siglaUfAutor=uf)) / max(1, ban["uf"].get(uf, 1))
    estado["comparativo_projetos"] = comp
    estado["comparativo_em"] = agora_iso()
    log("Comparativo de projetos atualizado")


def comparativo(estado, cfg, dias=30):
    """Presença nas votações nominais e alinhamento com a maioria do partido, comparados com as bancadas."""
    limite = (datetime.now() - timedelta(days=dias)).isoformat()
    res = [r for r in estado.get("votacoes_resumo", {}).values() if r.get("data", "") >= limite]
    ban = estado.get("bancadas") or {}
    def media(grupo, chave):
        membros = (ban.get(grupo) or {}).get(chave) if grupo else ban.get("total")
        if not res or not membros:
            return None
        votos = sum((r.get(grupo) or {}).get(chave, 0) for r in res) if grupo else sum(r.get("n", 0) for r in res)
        return round(100 * votos / (membros * len(res)))
    cp = estado.get("comparativo_projetos") or {}
    saida = {"votacoes": len(res), "camara": media(None, None), "deputados": {},
             "projetos_camara": round(cp.get("camara", 0), 1) if cp else None}
    for dep in cfg["deputados"]:
        vs = [v for v in estado.get("votos", []) if v["deputado"] == dep["nome"] and v["data"] >= limite]
        al = [v for v in vs if v.get("maioria_partido") and v["voto"] in ("Sim", "Não")]
        sp, uf = dep.get("partido") or "", dep.get("uf") or ""
        saida["deputados"][dep["nome"]] = {
            "partido": sp, "uf": uf,
            "presenca": round(100 * sum(1 for v in vs if v["voto"] not in ("Não votou", "")) / len(vs)) if vs else None,
            "presenca_partido": media("partido", sp) if sp else None, "presenca_uf": media("uf", uf) if uf else None,
            "alinhamento": round(100 * sum(1 for v in al if v["voto"] == v["maioria_partido"]) / len(al)) if al else None,
            "alinhamento_base": len(al),
            "projetos": (cp.get("deputados") or {}).get(dep["nome"]),
            "projetos_partido": round((cp.get("partido") or {}).get(sp, 0), 1) if sp in (cp.get("partido") or {}) else None,
            "projetos_uf": round((cp.get("uf") or {}).get(uf, 0), 1) if uf in (cp.get("uf") or {}) else None}
    return saida


TRANSPARENCIA_API = "https://api.portaldatransparencia.gov.br/api-de-dados"


def valor(v):
    """'1.234.567,89' (ou número) -> 1234567.89"""
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d,.-]", "", str(v or ""))
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s or 0)
    except ValueError:
        return 0.0


def verificar_emendas(cfg, estado):
    """Emendas parlamentares de cada um (Portal da Transparência): valores empenhados e pagos por cidade.
    Precisa da chave gratuita da API. Uma vez a cada 12 horas; avisa quando uma emenda recebe pagamento novo."""
    chave_api = (cfg.get("transparencia_chave") or "").strip()
    if not chave_api:
        estado.pop("emendas_erro", None)
        return
    agora = datetime.now()
    if estado.get("emendas_em", "") > (agora - timedelta(hours=12)).isoformat():
        return
    antigas = estado.get("emendas_pagos")  # código -> valor pago na última consulta
    primeira = antigas is None
    antigas, pagos = antigas or {}, {}
    saida = {}
    try:
        for dep in cfg["deputados"]:
            lista_e = []
            for ano in (agora.year, agora.year - 1):
                for pagina in range(1, 11):
                    q = urllib.parse.urlencode({"ano": ano, "nomeAutor": dep["nome"].upper(), "pagina": pagina})
                    r = json.loads(http_get("%s/emendas?%s" % (TRANSPARENCIA_API, q), accept="application/json",
                                            headers={"chave-api-dados": chave_api}).decode("utf-8"))
                    if not isinstance(r, list) or not r:
                        break
                    for x in r:
                        autor = norm(x.get("nomeAutor") or x.get("autor") or "")
                        if autor and not all(w in autor for w in norm(dep["nome"]).split()):
                            continue  # a busca é por parte do nome: confere que é ele(a) mesmo
                        lista_e.append({"codigo": str(x.get("codigoEmenda") or x.get("numeroEmenda") or ""), "ano": x.get("ano") or ano,
                                        "numero": str(x.get("numeroEmenda") or ""), "tipo": x.get("tipoEmenda") or "",
                                        "local": x.get("localidadeDoGasto") or "", "funcao": x.get("funcao") or "",
                                        "subfuncao": x.get("subfuncao") or "",
                                        "empenhado": valor(x.get("valorEmpenhado")), "liquidado": valor(x.get("valorLiquidado")),
                                        "pago": valor(x.get("valorPago")) + valor(x.get("valorRestoPago"))})
                    if len(r) < 15:
                        break
            unicas = {}
            for e in lista_e:  # a mesma emenda pode vir em mais de uma consulta
                unicas.setdefault(e["codigo"] or id(e), e)
            lista_e = list(unicas.values())
            locais = {}
            for e in lista_e:
                l = locais.setdefault(e["local"] or "Não informado", {"local": e["local"] or "Não informado", "empenhado": 0, "pago": 0, "n": 0})
                l["empenhado"] += e["empenhado"]
                l["pago"] += e["pago"]
                l["n"] += 1
            anos = {}
            for e in lista_e:
                a = anos.setdefault(str(e["ano"]), {"empenhado": 0, "pago": 0, "n": 0})
                a["empenhado"] += e["empenhado"]
                a["pago"] += e["pago"]
                a["n"] += 1
            saida[dep["nome"]] = {"anos": anos, "locais": sorted(locais.values(), key=lambda l: -l["empenhado"])[:300],
                                  "lista": sorted(lista_e, key=lambda e: -e["empenhado"])[:150]}
            for e in lista_e:
                velho = antigas.get(e["codigo"], 0)
                pagos[e["codigo"]] = e["pago"]
                if not primeira and e["codigo"] and e["pago"] > velho + 0.5:
                    notificar(cfg, estado, "emenda", dep["nome"], "Emenda paga: %s" % (e["local"] or e["funcao"] or "emenda"),
                              "R$ %s pagos agora (total pago R$ %s de R$ %s empenhados) · %s" % (
                                  moeda(e["pago"] - velho), moeda(e["pago"]), moeda(e["empenhado"]), e["funcao"]),
                              "https://portaldatransparencia.gov.br/emendas/%s" % e["codigo"] if e["codigo"] else "")
    except urllib.error.HTTPError as e:
        estado["emendas_erro"] = "A chave do Portal da Transparência foi recusada. Confira em Configurações." if e.code in (401, 403) else "Portal da Transparência respondeu com erro %s." % e.code
        log("ERRO nas emendas: %s" % e)
        return
    estado["emendas"] = saida
    estado["emendas_pagos"] = pagos
    estado.pop("emendas_erro", None)
    estado["emendas_em"] = agora_iso()
    log("Emendas: " + ", ".join("%s %d" % (k, len(v["lista"])) for k, v in saida.items()))


def moeda(v):
    return "{:,.2f}".format(v).replace(",", "#").replace(".", ",").replace("#", ".")


def juntar_config(cfg):
    """Grava ids, ementas e projetos descobertos sem apagar o que foi mudado na tela nesse meio tempo."""
    with TRAVA_CFG:
        atual = carregar_config()
        for dep in atual["deputados"]:
            velho = next((d for d in cfg["deputados"] if d["nome"] == dep["nome"]), None)
            if not velho:
                continue
            dep["id"] = dep.get("id") or velho.get("id")
            for c in ("partido", "uf", "perfil_em"):
                if velho.get(c):
                    dep[c] = velho[c]
            chave_de = lambda p: ("c", p.get("id")) if p.get("tipo") == "camara" else ("u", p.get("url"))
            existentes = {chave_de(p): p for p in dep["projetos"]}
            for p in velho["projetos"]:
                k = chave_de(p)
                if k in existentes:
                    if p.get("ementa"):
                        existentes[k]["ementa"] = p["ementa"]
                elif p.get("automatico"):
                    dep["projetos"].append(p)
        gravar_json(CONFIG, atual)


# ----------------------------------------------------------------------- Notícias
def ler_rss(url, origem):
    root = ET.fromstring(http_get(url))
    itens = list(root.iter("item"))
    saida = []
    for pos, item in enumerate(itens):
        titulo = html.unescape(item.findtext("title") or "").strip()
        fonte = (item.findtext("source") or "").strip()
        if fonte and titulo.endswith(" - " + fonte):
            titulo = titulo[: -len(" - " + fonte)]
        desc = item.findtext("description") or ""
        try:
            data = parsedate_to_datetime(item.findtext("pubDate"))
            data = data if data.tzinfo else data.replace(tzinfo=timezone.utc)
        except Exception:
            data = None
        saida.append({"titulo": titulo, "link": (item.findtext("link") or "").strip(), "fontes": {fonte} if fonte else set(),
                      "texto": html.unescape(re.sub(r"<[^>]+>", " ", desc)), "data": data,
                      "pos_rel": pos / max(1, len(itens)), "cobertura": max(1, desc.lower().count("<li")),
                      "origens": {origem}, "canais": {"imprensa"}})
    return saida


def _sem_ns(tag):
    return tag.split("}")[-1]


def ler_trends(url, origem):
    """Google Trends: o que os brasileiros estão buscando agora (com a notícia que explica a busca)."""
    root = ET.fromstring(http_get(url))
    itens = list(root.iter("item"))
    saida = []
    for pos, item in enumerate(itens):
        campos = {}
        noticias = []
        for el in item.iter():
            nome = _sem_ns(el.tag)
            if nome == "news_item":
                noticias.append({_sem_ns(x.tag): (x.text or "").strip() for x in el})
            elif el.text and nome not in campos:
                campos[nome] = el.text.strip()
        termo = html.unescape(campos.get("title", ""))
        if not termo:
            continue
        nt = noticias[0] if noticias else {}
        trafego = re.sub(r"\D", "", campos.get("approx_traffic", "")) or "0"
        trafego = int(trafego) * (1000 if "mil" in campos.get("approx_traffic", "").lower() else 1)
        titulo = html.unescape(nt.get("news_item_title") or "")
        try:
            data = parsedate_to_datetime(campos.get("pubDate"))
            data = data if data.tzinfo else data.replace(tzinfo=timezone.utc)
        except Exception:
            data = None
        saida.append({"titulo": titulo or termo.capitalize(), "link": nt.get("news_item_url") or campos.get("link") or
                      "https://trends.google.com/trending?geo=BR", "fontes": {"Buscas no Google"},
                      "texto": termo, "data": data, "pos_rel": pos / max(1, len(itens)),
                      "cobertura": 6 if trafego >= 100000 else 4 if trafego >= 10000 else 2 if trafego >= 1000 else 1,
                      "origens": {origem}, "canais": {"redes"}, "busca": termo,
                      "trafego": campos.get("approx_traffic", "")})
    return saida


def ler_reddit(url, origem):
    """Reddit (Atom): discussões que citam os deputados."""
    root = ET.fromstring(http_get(url))
    entradas = [e for e in root.iter() if _sem_ns(e.tag) == "entry"]
    saida = []
    for pos, e in enumerate(entradas):
        f = {_sem_ns(x.tag): x for x in e}
        titulo = html.unescape((f["title"].text or "") if "title" in f else "").strip()
        if not titulo or titulo.lower().startswith(("[meta]", "megathread", "discussão diária", "discussao diaria")):
            continue
        link = f["link"].get("href", "") if "link" in f else ""
        try:
            data = datetime.fromisoformat((f["updated"].text or "").replace("Z", "+00:00")) if "updated" in f else None
        except Exception:
            data = None
        saida.append({"titulo": titulo, "link": link, "fontes": {"Reddit"}, "texto": "", "data": data,
                      "pos_rel": pos / max(1, len(entradas)), "cobertura": 2, "origens": {origem}, "canais": {"redes"}})
    return saida


def coletar_noticias(cfg):
    nc = cfg["noticias"]
    feeds = []
    if nc.get("usar_google_news", True):
        feeds.append((GNEWS % ("", ""), "geral"))
    if nc.get("buscar_por_nome", True):
        for dep in cfg["deputados"]:
            q = urllib.parse.urlencode({"q": '"%s" when:3d' % dep["nome"]}) + "&"
            feeds.append((GNEWS % ("/search", q), dep["nome"]))
    if nc.get("buscar_congresso", True):  # movimentações dentro do Congresso
        q = urllib.parse.urlencode({"q": '"Câmara dos Deputados" OR Senado OR Congresso OR plenário when:1d'}) + "&"
        feeds.append((GNEWS % ("/search", q), "Congresso"))
    feeds += [(u, "geral") for u in nc.get("feeds_extras", [])]
    # notícias sobre os temas de cada deputado
    for dep in cfg["deputados"]:
        for tema in dep.get("temas", [])[:6]:
            q = urllib.parse.urlencode({"q": '"%s" when:1d' % tema}) + "&"
            feeds.append((GNEWS % ("/search", q), "tema"))
    # notícias das cidades da base eleitoral de cada um
    for dep in cfg["deputados"]:
        for cid in dep.get("cidades", [])[:8]:
            q = urllib.parse.urlencode({"q": '"%s" when:2d' % cid}) + "&"
            feeds.append((GNEWS % ("/search", q), "base"))
    if nc.get("usar_redes", True):  # redes: buscas em alta e discussões que citam os deputados
        feeds.append(("https://trends.google.com/trending/rss?geo=BR", "redes"))
        for dep in cfg["deputados"]:
            q = urllib.parse.urlencode({"q": '"%s"' % dep["nome"], "sort": "new", "t": "week"})
            feeds.append(("https://www.reddit.com/search.rss?" + q, dep["nome"]))
    juntas = []
    for url, origem in feeds:
        try:
            leitor = ler_trends if "trends.google" in url else ler_reddit if "reddit.com" in url else ler_rss
            itens = leitor(url, origem)
        except Exception as e:
            log("ERRO ao ler notícias (%s): %s" % (origem, e))
            continue
        for it in itens:
            it["tok"] = tokens(it["titulo"])
            igual = next((j for j in juntas if it["tok"] and j["tok"] and
                          len(it["tok"] & j["tok"]) / len(it["tok"] | j["tok"]) >= 0.5), None)
            if igual:
                igual["cobertura"] += it["cobertura"]
                igual["fontes"] |= it["fontes"]
                igual["origens"] |= it["origens"]
                igual["canais"] |= it["canais"]
                igual.setdefault("busca", it.get("busca"))
                igual.setdefault("trafego", it.get("trafego"))
                igual["pos_rel"] = min(igual["pos_rel"], it["pos_rel"])
            else:
                juntas.append(it)
    return juntas


def palavras_originais(texto, alvo):
    vistos, saida = set(), []
    for w in re.findall(r"\w{3,}", texto):
        k = norm(w)
        if k in alvo and k not in vistos:
            vistos.add(k)
            saida.append(w.lower())
    return saida


GENERICOS = set("""sao paulo rio janeiro estado estados brasil brasileiro brasileira brasileiros pais governo
federal municipio municipios municipal uniao publico publica publicos publicas poder executivo legislativo camara
deputados deputado senado congresso caso casos pessoa pessoas nacional dia dias mil milhoes bilhoes programa
politica sistema servico servicos acao acoes medida medidas projeto projetos proposta norma normas regra regras
geral sobre segunda primeira terceiro terca quarta quinta sexta sabado domingo hoje ontem semana mes meses
confirma anuncia diz afirma defende pede quer faz fazer vai sera pode podem deve devem apos entre ainda""".split())


def seq_significativa(texto):
    return [w for w in re.findall(r"[a-z0-9]{3,}", norm(texto)) if w not in STOP and w not in GENERICOS]


def expressoes(texto):
    """Pares de palavras seguidas e significativas: 'merenda escolar', 'credito rural'..."""
    ws = seq_significativa(texto)
    return {(a, b) for a, b in zip(ws, ws[1:])}


def ligacoes(dep, n):
    texto = norm(n["titulo"] + " " + n["texto"])
    titulo = n["titulo"]  # só o título: o resumo do Google traz manchetes de outras notícias
    tok_t = set(seq_significativa(titulo))
    exp_t = expressoes(titulo)
    achados = []
    for p in dep["projetos"]:
        chaves = [k for k in p.get("palavras_chave", []) if contem(texto, k)]
        ementa = p.get("ementa", "")
        exp_c = exp_t & expressoes(ementa)
        comuns = tok_t & set(seq_significativa(ementa))
        if chaves or (exp_c and len(comuns) >= 2):
            motivo = chaves or [" ".join(palavras_originais(titulo, set(e))) for e in sorted(exp_c)][:2]
            ident = p.get("identificacao") or p.get("url")
            bloq = dep.get("_bloqueio", ())
            if all((norm(ident), norm(x).strip()) in bloq for x in motivo):
                continue  # o usuário já disse que essas expressões não têm relação com esse projeto
            achados.append({"identificacao": p.get("identificacao") or p.get("url"), "apelido": p.get("apelido", ""),
                            "motivo": ", ".join(motivo),
                            "link": link_camara(p["id"]) if p.get("tipo") == "camara" else p.get("url")})
    return achados[:3]


def termometro(dep, n, agora):
    texto = norm(n["titulo"] + " " + n["texto"])
    alta = 35 * (0.6 * (1 - n["pos_rel"]) + 0.4 * min(n["cobertura"], 6) / 6)
    temas = [t for t in dep.get("temas", []) if contem(texto, t)]
    base = [c for c in dep.get("cidades", []) if contem(texto, c)]
    projs = ligacoes(dep, n)
    cita = contem(texto, dep["nome"]) or dep["nome"] in n["origens"]  # veio da busca exata pelo nome
    horas = (agora - n["data"]).total_seconds() / 3600 if n.get("data") else 24
    frescor = 10 if horas <= 6 else 6 if horas <= 24 else 2
    nota = alta + min(25, 13 * len(temas)) + (20 if projs else 0) + (10 if cita else 0) + (15 if base else 0) + frescor
    nota -= 15 if n["delicada"] else 0
    motivos = []
    if projs:
        motivos.append("ligada a projeto")
    if cita:
        motivos.append("cita %s" % dep["nome"])
    if base:
        motivos.append("base: " + ", ".join(base[:3]))
    if temas:
        motivos.append("temas: " + ", ".join(temas))
    if not motivos:
        motivos.append("em alta, fora dos temas")
    return {"nota": max(0, min(100, round(nota))), "temas": temas, "base": base, "projetos": projs, "cita": bool(cita), "motivos": motivos}


ASSUNTOS = [
    ("Congresso", ["camara", "senado", "congresso", "deputad", "senador", "plenario", "votacao", "vota ", "votar",
                   "pec ", "projeto de lei", "cpi", "comissao", "relator", "bancada", "lider do", "presidente da camara"]),
    ("Governo", ["lula", "planalto", "ministro", "ministerio", "governo federal", "presidente da republica", "esplanada"]),
    ("Justiça", ["stf", "supremo", "tse", "stj", "moraes", "dino", "justica", "tribunal", "julgamento", "pgr"]),
    ("Economia", ["economia", "pib", "inflacao", "juros", "selic", "dolar", "imposto", "tribut", "mercado", "bolsa",
                  "emprego", "salario", "orcamento", "fiscal", "receita"]),
    ("Saúde", ["saude", "sus", "hospital", "vacina", "doenca", "mpox", "dengue", "medic", "epidemia", "anvisa"]),
    ("Educação", ["educacao", "escola", "universidade", "enem", "professor", "ensino", "creche", "aluno", "merenda"]),
    ("Segurança", ["seguranca", "policia", "crime", "violencia", "preso", "prisao", "operacao", "faccao", "homicidio"]),
    ("Agro", ["agro", "safra", "rural", "agricult", "pecuaria", "produtor", "colheita", "soja", "milho"]),
    ("Esportes", ["futebol", "campeonato", "copa ", "jogo", "time ", "gol ", "selecao", "olimpi"]),
]


def assuntos(n):
    t = " " + norm(n["titulo"]) + " "
    achados = [nome for nome, chaves in ASSUNTOS if any(k in t for k in chaves)]
    if "Congresso" in n.get("origens", set()) and "Congresso" not in achados:
        achados.insert(0, "Congresso")
    return achados


def tendencias(ranking, estado):
    """Compara com a verificação anterior: 'nova' (acabou de aparecer) ou 'subindo' (ganhou força).
    O selo 'subindo' fica por 1 hora depois da última alta."""
    hist = estado.setdefault("historico_noticias", {})
    primeira = not hist
    agora = agora_iso()
    uma_hora = (datetime.now() - timedelta(hours=1)).isoformat()
    for pos, r in enumerate(ranking):
        h = hist.get(r["chave"])
        if h is None:
            tend, alta = ("" if primeira else "nova"), ""
        elif r["cobertura"] > h["cob"] or pos < h["pos"] - 1 or r["max"] > h["max"] + 4:
            tend, alta = "subindo", agora
        elif h.get("alta", "") > uma_hora:
            tend, alta = "subindo", h["alta"]
        else:
            tend, alta = "", h.get("alta", "")
        r["tendencia"] = tend
        forca = r["max"] + 5 * min(r["cobertura"], 10)  # nota + cobertura: o "tamanho" do assunto
        serie = list((h or {}).get("s", []))
        if serie and serie[-1][0] > (datetime.now() - timedelta(minutes=25)).isoformat():
            serie[-1] = [serie[-1][0], forca]
        else:
            serie.append([agora, forca])
        serie = serie[-48:]
        r["serie"] = serie
        hist[r["chave"]] = {"cob": r["cobertura"], "pos": pos, "max": r["max"], "alta": alta, "s": serie,
                            "visto": (h or {}).get("visto", agora), "ultimo": agora}
    limite = (datetime.now() - timedelta(days=3)).isoformat()
    for k in [k for k, v in hist.items() if v.get("ultimo", "") < limite]:
        del hist[k]


def verificar_noticias(cfg, estado):
    agora = datetime.now(timezone.utc)
    for dep in cfg["deputados"]:
        dep["_bloqueio"] = {(norm(b.get("projeto")), norm(x).strip()) for b in cfg.get("sem_relacao", [])
                            if b.get("deputado") == dep["nome"] for x in str(b.get("motivo") or "").split(",") if x.strip()}
    ranking = []
    for n in coletar_noticias(cfg):
        n["delicada"] = any(w in norm(n["titulo"] + " " + n["texto"]) for w in DELICADAS)
        por = {dep["nome"]: termometro(dep, n, agora) for dep in cfg["deputados"]}
        # foco: só entra o que envolve o Baleia Rossi ou a Marussa Boldrin
        if not any(t["cita"] or t["projetos"] or t["temas"] or t["base"] for t in por.values()):
            continue
        outros = []
        texto_n = norm(n["titulo"] + " " + n["texto"])
        for pp in estado.get("parlamentares", []):
            nm = pp.get("nome") or ""
            if len(nm) >= 8 and " " in nm.strip() and contem(texto_n, nm):
                outros.append("%s (%s-%s)" % (nm, pp["partido"], pp["uf"]) if pp.get("partido") else nm)
            if len(outros) >= 4:
                break
        ranking.append({"titulo": n["titulo"], "link": n["link"], "outros": outros, "fontes": sorted(n["fontes"])[:4],
                        "data": n["data"].isoformat() if n.get("data") else "", "delicada": n["delicada"],
                        "chave": hashlib.sha1(" ".join(sorted(n["tok"])).encode()).hexdigest()[:12],
                        "deputados": por, "max": max([v["nota"] for v in por.values()] or [0]),
                        "assuntos": (["Base"] if any(t["base"] for t in por.values()) else []) + assuntos(n), "cobertura": n["cobertura"], "canais": sorted(n["canais"]),
                        "busca": n.get("busca") or "", "trafego": n.get("trafego") or ""})
    apr = estado.get("aprendizado")
    for r in ranking:  # o termômetro aprende com o que a equipe comenta e ignora
        aj = ajuste_aprendido(apr, r["titulo"], r["assuntos"])
        r["aprendido"] = aj
        if abs(aj) >= 2:
            for t in r["deputados"].values():
                t["nota"] = max(0, min(100, t["nota"] + aj))
                t["motivos"].append("aprendido %s%d" % ("+" if aj > 0 else "−", abs(aj)))
            r["max"] = max([v["nota"] for v in r["deputados"].values()] or [0])
    ranking.sort(key=lambda r: r["max"], reverse=True)
    topo = ranking[: max(40, int(cfg["noticias"].get("tamanho_ranking", 40)))]
    extras = [r for r in ranking if "redes" in r["canais"]][:12] + [r for r in ranking if "Congresso" in r["assuntos"]][:12]
    ranking = topo + [r for i, r in enumerate(extras) if r not in topo and r not in extras[:i]]
    ranking.sort(key=lambda r: r["max"], reverse=True)
    tendencias(ranking, estado)
    registrar_temas(estado, ranking)
    verificar_crise(cfg, estado, ranking)
    registrar_base(estado, ranking)
    try:
        guardar_historico(ranking)
    except Exception as e:
        log("ERRO no histórico de notícias: %s" % e)
    alertadas = estado.setdefault("alertadas", {})
    limite = (datetime.now() - timedelta(days=7)).isoformat()
    for k in [k for k, v in alertadas.items() if v < limite]:
        del alertadas[k]
    for r in ranking:
        for dep, t in r["deputados"].items():
            for p in t["projetos"]:
                k = "%s|%s|%s" % (dep, p["identificacao"], r["chave"])
                if k not in alertadas:
                    alertadas[k] = agora_iso()
                    notificar(cfg, estado, "noticia", dep, "Notícia em alta ligada ao %s%s" % (
                        p["identificacao"], " (%s)" % p["apelido"] if p["apelido"] else ""),
                        "%s — termômetro %d/100 · ligação: %s" % (r["titulo"], t["nota"], p["motivo"]), r["link"])
    boas = estado.setdefault("pautas_boas", {})
    for r in ranking:
        if r["max"] >= 70 and r["chave"] not in boas:
            boas[r["chave"]] = {"titulo": r["titulo"], "visto": agora_iso(), "max": r["max"]}
    limite30 = (datetime.now() - timedelta(days=35)).isoformat()
    for k in [k for k, v in boas.items() if v.get("visto", "") < limite30]:
        del boas[k]
    estado["ranking"] = ranking
    estado["noticias_em"] = agora_iso()
    log("Notícias: %d no ranking" % len(ranking))


# ------------------------------------------------------------- Frases dos discursos
PROCEDIMENTO = ["sr. presidente", "sra. presidente", "senhor presidente", "senhora presidente", "peco", "solicito",
                "registrar", "registro", "pela ordem", "obrigad", "muito obrigad", "boa tarde", "bom dia", "boa noite",
                "concedo", "tempo", "orientacao", "encaminho", "palavra", "colegas deputados", "nobres", "v.exa", "vossa excelencia"]
FORTES = ["brasil", "brasileir", "famil", "produtor", "trabalh", "emprego", "imposto", "saude", "educa", "seguranca",
          "mulher", "jovem", "crianca", "futuro", "desenvolv", "investimento", "renda", "agro", "povo", "cidade", "municipio"]


def frases_de(texto, palavras="", n=3):
    """As frases mais fortes de um discurso, prontas para citar: nem longas nem curtas, com conteúdo e sem formalidades."""
    texto = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", texto or ""))).strip()[:8000]
    if len(texto) < 60:
        return []
    texto = re.sub(r"(?i)^(o|a)\s+sr[a]?\.\s+[^()]{3,60}(\([^)]*\))?\s*[-–—]?\s*", "", texto)
    chaves = tokens(palavras)
    cand = []
    for i, f in enumerate(re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ú\"“])", texto)):
        f = f.strip(" \"“”-–—")
        if not 60 <= len(f) <= 220 or f.count("(") != f.count(")"):
            continue
        fn = norm(f)
        if any(p in fn for p in PROCEDIMENTO) or fn.startswith(("e ", "mas ", "entao ", "portanto ")):
            continue
        nota = len(tokens(f) & chaves) * 3 + sum(1 for w in FORTES if w in fn) + (2 if re.search(r"\d", f) else 0)
        nota += 1 if f.endswith("!") else 0
        nota += 1 if 90 <= len(f) <= 180 else 0
        nota -= i * 0.02  # empate: as do começo
        cand.append((nota, i, f))
    melhores = sorted(cand, reverse=True)[:n]
    boas = [x for x in melhores if x[0] > 0] or melhores[:2]
    return [f for _n, _i, f in sorted(boas, key=lambda x: x[1])]


# ------------------------------------------------------------- Termômetro que aprende
def _apr_conta(tabela, chave_, acao, sinal):
    v = tabela.setdefault(chave_, [0, 0])
    v[0 if acao == "comentado" else 1] = max(0, v[0 if acao == "comentado" else 1] + sinal)
    if v == [0, 0]:
        del tabela[chave_]


def aprender(e, titulo, assuntos_, acao, sinal=1):
    """Guarda o que a equipe comenta e o que ignora (palavras do título e assuntos) para ajustar o termômetro."""
    if acao not in ("comentado", "ignorar") or not titulo:
        return
    apr = e.get("aprendizado") or {}
    e["aprendizado"] = apr
    apr.setdefault("tok", {})
    apr.setdefault("ass", {})
    for w in tokens(titulo):
        _apr_conta(apr["tok"], w, acao, sinal)
    for a in assuntos_ or []:
        _apr_conta(apr["ass"], a, acao, sinal)
    if len(apr["tok"]) > 2000:  # fica com as palavras mais usadas
        apr["tok"] = dict(sorted(apr["tok"].items(), key=lambda kv: -sum(kv[1]))[:1500])


def ajuste_aprendido(apr, titulo, assuntos_):
    """De -10 a +10: quanto a equipe costuma comentar (ou ignorar) notícias parecidas."""
    if not apr:
        return 0
    soma, peso = 0.0, 0.0
    for tab, chaves_, forca in ((apr.get("tok", {}), tokens(titulo), 1.0), (apr.get("ass", {}), assuntos_ or [], 1.5)):
        for k in chaves_:
            c, i = tab.get(k, [0, 0])
            if c + i < 2:
                continue
            w = forca * min(c + i, 10)
            soma += w * (c - i) / (c + i + 1)
            peso += w
    return 0 if not peso else max(-10, min(10, round(12 * soma / peso)))


# ------------------------------------------------------------- Temas da semana
def registrar_temas(estado, ranking):
    hoje = datetime.now().strftime("%Y-%m-%d")
    td = estado.setdefault("temas_dia", {})
    dia = td.setdefault(hoje, {})
    for r in ranking:
        for dep, t in r["deputados"].items():
            if t["nota"] < 30:
                continue
            d = dia.setdefault(dep, {})
            unicos = {}
            for tema in [a for a in r.get("assuntos", []) if a != "Base"] + t.get("temas", []):
                unicos.setdefault(norm(tema), tema)  # "Agro" (assunto) e "agro" (tema) contam uma vez só
            for tema in unicos.values():
                lst = d.setdefault(tema, [])
                if r["chave"] not in lst and len(lst) < 300:
                    lst.append(r["chave"])
    for k in [k for k in td if k < (datetime.now() - timedelta(days=15)).strftime("%Y-%m-%d")]:
        del td[k]


def temas_semana(estado):
    """Temas mais falados nos últimos 7 dias contra os 7 anteriores (notícias diferentes), por deputado."""
    td = estado.get("temas_dia", {})
    corte = (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")
    saida = {}
    contas = {}
    for dia, deps in td.items():
        lado = 0 if dia >= corte else 1
        for dep, temas in deps.items():
            for tema, chaves_ in temas.items():
                contas.setdefault(dep, {}).setdefault(tema, (set(), set()))[lado].update(chaves_)
    for dep, temas in contas.items():
        lst = [{"tema": t, "agora": len(a), "antes": len(b - a)} for t, (a, b) in temas.items()]
        lst = [x for x in lst if x["agora"] or x["antes"]]
        lst.sort(key=lambda x: (-x["agora"], -x["antes"]))
        saida[dep] = lst[:10]
    return saida


# ------------------------------------------------------------- Anotações e tarefas
def anotar(dados):
    """Anotação da equipe em um projeto (acao: nova / apagar)."""
    ch, acao = str(dados.get("chave") or "")[:200], dados.get("acao")
    if not ch:
        raise ValueError("projeto não informado")
    with TRAVA:
        e = ler_json(ESTADO, {})
        an = e.setdefault("anotacoes", {})
        lst = an.setdefault(ch, [])
        if acao == "nova":
            texto = str(dados.get("texto") or "").strip()[:1500]
            if texto:
                lst.insert(0, {"id": hashlib.sha1((ch + texto + agora_iso()).encode()).hexdigest()[:10], "texto": texto,
                               "autor": str(dados.get("autor") or "").strip()[:60], "quando": agora_iso()})
                del lst[100:]
        elif acao == "apagar":
            an[ch] = [a for a in lst if a.get("id") != dados.get("id")]
        if not an.get(ch):
            an.pop(ch, None)
        gravar_json(ESTADO, e)


def tarefa(dados):
    """Lista de tarefas do gabinete (acao: nova / feita / desfazer / apagar)."""
    acao = dados.get("acao")
    with TRAVA:
        e = ler_json(ESTADO, {})
        ts = e.setdefault("tarefas", [])
        if acao == "nova":
            texto = str(dados.get("texto") or "").strip()[:400]
            if not texto:
                raise ValueError("escreva a tarefa")
            prazo = str(dados.get("prazo") or "")
            lig = dados.get("ligado") if isinstance(dados.get("ligado"), dict) else None
            ts.append({"id": hashlib.sha1((texto + agora_iso()).encode()).hexdigest()[:10], "texto": texto,
                       "prazo": prazo if re.match(r"^\d{4}-\d{2}-\d{2}$", prazo) else "",
                       "responsavel": str(dados.get("responsavel") or "").strip()[:60],
                       "deputado": str(dados.get("deputado") or "").strip()[:60],
                       "ligado": {k: str(lig.get(k) or "")[:300] for k in ("tipo", "ref", "titulo", "link")} if lig else None,
                       "feita": False, "criada": agora_iso()})
        else:
            for t in ts:
                if t["id"] == dados.get("id"):
                    if acao == "feita":
                        t["feita"], t["feita_em"] = True, agora_iso()
                    elif acao == "desfazer":
                        t["feita"] = False
                        t.pop("feita_em", None)
            if acao == "apagar":
                e["tarefas"] = [t for t in ts if t["id"] != dados.get("id")]
        limite = (datetime.now() - timedelta(days=30)).isoformat()  # feitas somem depois de 30 dias
        e["tarefas"] = [t for t in e["tarefas"] if not t.get("feita") or t.get("feita_em", "") >= limite][-300:]
        gravar_json(ESTADO, e)


def verificar_tarefas(cfg, estado):
    """Avisa (uma vez) quando o prazo de uma tarefa é hoje ou amanhã, ou já passou."""
    av = estado.setdefault("tarefas_avisadas", {})
    hoje = datetime.now().date()
    with TRAVA:  # as tarefas são do painel: lê a versão mais nova
        ts = ler_json(ESTADO, {}).get("tarefas", [])
    for t in ts:
        if t.get("feita") or not t.get("prazo"):
            continue
        try:
            dias = (datetime.strptime(t["prazo"], "%Y-%m-%d").date() - hoje).days
        except ValueError:
            continue
        if dias > 1:
            continue
        k = "%s|%s" % (t["id"], t["prazo"])
        if k in av:
            continue
        av[k] = agora_iso()
        quando = "vence hoje" if dias == 0 else "vence amanhã" if dias == 1 else "venceu em %s" % datetime.strptime(t["prazo"], "%Y-%m-%d").strftime("%d/%m")
        notificar(cfg, estado, "tarefa", "Equipe", "Tarefa %s: %s" % (quando, t["texto"][:120]),
                  " · ".join(x for x in [t.get("responsavel") and "Responsável: " + t["responsavel"], t.get("deputado"),
                                         (t.get("ligado") or {}).get("titulo")] if x)[:400], (t.get("ligado") or {}).get("link") or "")
    limite = (datetime.now() - timedelta(days=60)).isoformat()
    for k in [k for k, v in av.items() if v < limite]:
        del av[k]


# ------------------------------------------------------------- Datas comemorativas
DATAS_FIXAS = [
    ("01-01", "Confraternização Universal"), ("01-24", "Dia Nacional do Aposentado"), ("01-30", "Dia da Saudade"),
    ("02-04", "Dia Mundial do Câncer"), ("03-08", "Dia Internacional da Mulher"), ("03-15", "Dia do Consumidor"),
    ("03-21", "Dia Internacional contra a Discriminação Racial"), ("03-22", "Dia Mundial da Água"),
    ("04-02", "Dia Mundial de Conscientização do Autismo"), ("04-07", "Dia Mundial da Saúde"),
    ("04-19", "Dia dos Povos Indígenas"), ("04-21", "Tiradentes"), ("04-28", "Dia da Educação"),
    ("05-01", "Dia do Trabalhador"), ("05-12", "Dia da Enfermagem"), ("05-18", "Dia de Combate ao Abuso Sexual de Crianças"),
    ("05-25", "Dia da Indústria"), ("05-31", "Dia Mundial sem Tabaco"), ("06-05", "Dia Mundial do Meio Ambiente"),
    ("06-12", "Dia contra o Trabalho Infantil"), ("06-14", "Dia Mundial do Doador de Sangue"),
    ("07-20", "Dia do Amigo"), ("07-25", "Dia do Motorista"), ("07-28", "Dia do Agricultor"),
    ("08-11", "Dia do Estudante"), ("08-22", "Dia do Folclore"), ("08-25", "Dia do Soldado"),
    ("09-07", "Independência do Brasil"), ("09-21", "Dia da Árvore e Dia da Pessoa com Deficiência"),
    ("09-27", "Dia do Idoso (Estatuto)"), ("10-01", "Dia Internacional da Pessoa Idosa"), ("10-12", "Dia das Crianças"),
    ("10-15", "Dia do Professor"), ("10-16", "Dia Mundial da Alimentação"), ("10-28", "Dia do Servidor Público"),
    ("11-02", "Finados"), ("11-15", "Proclamação da República"), ("11-20", "Dia da Consciência Negra"),
    ("11-25", "Dia de Combate à Violência contra a Mulher"), ("12-01", "Dia Mundial de Luta contra a Aids"),
    ("12-03", "Dia Internacional da Pessoa com Deficiência"), ("12-10", "Dia dos Direitos Humanos"),
    ("12-25", "Natal"),
]
CAMPANHAS = {1: "Janeiro Branco (saúde mental)", 2: "Fevereiro Roxo e Laranja (Alzheimer, lúpus e leucemia)",
             4: "Abril Azul (autismo)", 5: "Maio Amarelo (trânsito) e Maio Laranja (infância)", 6: "Junho Vermelho (doação de sangue)",
             7: "Julho Amarelo (hepatites)", 8: "Agosto Lilás (violência contra a mulher)", 9: "Setembro Amarelo (prevenção ao suicídio)",
             10: "Outubro Rosa (câncer de mama)", 11: "Novembro Azul (saúde do homem)", 12: "Dezembro Vermelho (HIV/Aids)"}


def _domingo(ano, mes, n):
    d = datetime(ano, mes, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(days=7 * (n - 1))


def _pascoa(a):
    b, c = a % 19, a // 100
    h = (c - c // 4 - (8 * c + 13) // 25 + 19 * b + 15) % 30
    i = h - (h // 28) * (1 - (h // 28) * (29 // (h + 1)) * ((21 - b) // 11))
    j = (a + a // 4 + i + 2 - c + c // 4) % 7
    m = 3 + (i - j + 40) // 44
    return datetime(a, m, i - j + 28 - 31 * (m // 4))


def datas_do_ano(cfg, ano):
    saida = [(datetime.strptime("%d-%s" % (ano, md), "%Y-%m-%d"), t, "nacional") for md, t in DATAS_FIXAS]
    saida += [(_domingo(ano, 5, 2), "Dia das Mães", "nacional"), (_domingo(ano, 8, 2), "Dia dos Pais", "nacional"),
              (_pascoa(ano), "Páscoa", "nacional"), (_pascoa(ano) - timedelta(days=47), "Carnaval", "nacional")]
    saida += [(datetime(ano, m, 1), t, "campanha") for m, t in CAMPANHAS.items()]
    for linha in cfg.get("datas", []):
        m = re.match(r"\s*(\d{1,2})/(\d{1,2})\s*[-–:]?\s*(.+)", str(linha))
        if m:
            try:
                saida.append((datetime(ano, int(m.group(2)), int(m.group(1))), m.group(3).strip()[:120], "minha"))
            except ValueError:
                pass
    return saida


def proximas_datas(cfg, dias=45):
    hoje = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    fim = hoje + timedelta(days=dias)
    saida = []
    for d, t, tipo in datas_do_ano(cfg, hoje.year) + datas_do_ano(cfg, hoje.year + 1):
        if hoje <= d <= fim:
            saida.append({"data": d.strftime("%Y-%m-%d"), "titulo": t, "tipo": tipo, "dias": (d - hoje).days})
    saida.sort(key=lambda x: (x["data"], x["tipo"] != "minha"))
    return saida


def verificar_datas(cfg, estado):
    """Avisa 3 dias antes das datas importantes (dá tempo de preparar post e vídeo)."""
    av = estado.setdefault("datas_avisadas", {})
    for d in proximas_datas(cfg, 3):
        if d["dias"] != 3 and not (d["tipo"] == "minha" and d["dias"] <= 3):
            continue
        k = "%s|%s" % (d["data"], d["titulo"])
        if k in av:
            continue
        av[k] = agora_iso()
        notificar(cfg, estado, "data", "Equipe", "Em %d dia%s: %s" % (d["dias"], "" if d["dias"] == 1 else "s", d["titulo"]) if d["dias"] else "Hoje: " + d["titulo"],
                  "%s · bom momento para preparar post, vídeo ou nota." % datetime.strptime(d["data"], "%Y-%m-%d").strftime("%d/%m"))
    limite = (datetime.now() - timedelta(days=400)).isoformat()
    for k in [k for k, v in av.items() if v < limite]:
        del av[k]


# ------------------------------------------------------------- Projetos parados
def dias_parado(p):
    datas = [str(p.get("data") or "")[:10]] + [str(e.get("data") or "")[:10] for e in ((p.get("senado") or {}).get("eventos") or [])[:1]]
    datas = [d for d in datas if re.match(r"^\d{4}-\d{2}-\d{2}$", d)]
    if not datas:
        return None
    return (datetime.now().date() - datetime.strptime(max(datas), "%Y-%m-%d").date()).days


def verificar_parados(cfg, estado):
    """Avisa uma vez quando um projeto passa de 90 dias sem andar."""
    primeira = "parados_avisados" not in estado
    av = estado.setdefault("parados_avisados", {})
    for k, p in estado.get("projetos", {}).items():
        if p.get("arquivado") or p.get("virou_lei") or re.search(r"arquivad|transformad", norm(p.get("situacao"))):
            continue
        d = dias_parado(p)
        if d is None or d < 90:
            continue
        ch = "%s|%s" % (k, str(p.get("data") or "")[:10])
        if ch in av:
            continue
        av[ch] = agora_iso()
        if not primeira:
            notificar(cfg, estado, "parado", p.get("deputado", ""), "Parado há %d dias: %s%s" % (
                d, p.get("identificacao", ""), " (%s)" % p["apelido"] if p.get("apelido") else ""),
                "Sem movimentação desde %s%s. Vale cobrar o relator ou pedir inclusão em pauta." % (
                    _dm(p.get("data")), " na " + p["orgao"] if p.get("orgao") else ""), p.get("link", ""))
    for ch in [ch for ch in av if ch.rsplit("|", 1)[0] not in estado.get("projetos", {})]:
        del av[ch]


# ------------------------------------------------------------- Contatos (relator e presidente da comissão)
def link_deputado(id_, nome=""):
    if id_:
        return "https://www.camara.leg.br/deputados/%s" % id_
    return "https://www.camara.leg.br/deputados/quem-sao/resultado?search=" + urllib.parse.quote(nome or "")


def verificar_contatos(cfg, estado):
    """Presidente de cada comissão onde os projetos estão e o gabinete (e-mail e telefone) de relatores e presidentes."""
    orgs = estado.setdefault("orgaos_cache", {})
    gabs = estado.setdefault("gabinetes", {})
    agora = datetime.now()
    semana = (agora - timedelta(days=7)).isoformat()
    mes = (agora - timedelta(days=30)).isoformat()
    consultas = 0
    ids_org = {p.get("orgao_id") for p in estado.get("projetos", {}).values() if p.get("orgao_id")}
    ids_org |= {c["id"] for cs in estado.get("comissoes", {}).values() for c in cs if c.get("id")}
    for oid in sorted(ids_org, key=str):
        oid = str(oid)
        if orgs.get(oid, {}).get("em", "") > semana or consultas >= 25:
            continue
        consultas += 1
        try:
            membros = paginas("%s/orgaos/%s/membros?itens=100" % (CAMARA_API, oid), 3)
        except Exception as e:
            log("ERRO nos membros do órgão %s: %s" % (oid, e))
            orgs[oid] = dict(orgs.get(oid, {}), em=agora_iso())
            continue
        pres = next((m for m in membros if norm(m.get("titulo")) == "presidente"), None) or \
            next((m for m in membros if norm(m.get("titulo")).startswith("presidente")), None)
        orgs[oid] = {"em": agora_iso(), "presidente": {"nome": pres.get("nome"), "id": pres.get("id"), "partido": pres.get("siglaPartido") or "",
                                                       "uf": pres.get("siglaUf") or ""} if pres else None}
    por_nome = {norm(p.get("nome")): p.get("id") for p in estado.get("parlamentares", []) if p.get("id")}
    precisa = set()
    for p in estado.get("projetos", {}).values():
        rel = p.get("relator")
        if rel and not rel.get("id"):
            rel["id"] = por_nome.get(norm(re.sub(r"(?i)^dep(utad[oa])?\.?\s+", "", rel.get("nome") or "")))
        if rel and rel.get("id"):
            precisa.add(rel["id"])
        pres = (orgs.get(str(p.get("orgao_id"))) or {}).get("presidente")
        if pres and pres.get("id"):
            precisa.add(pres["id"])
    g = 0
    for did in sorted(precisa, key=str):
        if gabs.get(str(did), {}).get("em", "") > mes or g >= 20:
            continue
        g += 1
        try:
            st = (http_json("%s/deputados/%s" % (CAMARA_API, did)).get("dados") or {}).get("ultimoStatus") or {}
            gab = st.get("gabinete") or {}
            gabs[str(did)] = {"em": agora_iso(), "email": st.get("email") or gab.get("email") or "", "telefone": gab.get("telefone") or "",
                              "sala": " ".join(x for x in [gab.get("sala") and "Sala " + gab["sala"], gab.get("predio") and "Anexo " + gab["predio"]] if x)}
        except Exception as e:
            log("ERRO no gabinete %s: %s" % (did, e))
    if consultas or g:
        log("Contatos: %d comissões e %d gabinetes atualizados" % (consultas, g))


def contatos_do_projeto(estado, p):
    saida = []
    gabs = estado.get("gabinetes", {})
    rel = p.get("relator")
    if rel and rel.get("nome"):
        nome = re.sub(r"(?i)^dep(utad[oa])?\.?\s+", "", rel["nome"])
        saida.append(dict({"papel": "Relator(a)", "nome": nome, "partido": rel.get("partido", ""), "uf": rel.get("uf", ""),
                           "orgao": rel.get("orgao", ""), "link": link_deputado(rel.get("id"), nome)},
                          **{k: v for k, v in gabs.get(str(rel.get("id")), {}).items() if k != "em"}))
    pres = (estado.get("orgaos_cache", {}).get(str(p.get("orgao_id"))) or {}).get("presidente")
    if pres and pres.get("nome"):
        saida.append(dict({"papel": "Presidente da %s" % (p.get("orgao") or "comissão"), "nome": pres["nome"], "partido": pres.get("partido", ""),
                           "uf": pres.get("uf", ""), "orgao": p.get("orgao", ""), "link": link_deputado(pres.get("id"), pres["nome"])},
                          **{k: v for k, v in gabs.get(str(pres.get("id")), {}).items() if k != "em"}))
    return saida


# ------------------------------------------------------------- Mapa das emendas (IBGE)
UF_COD = {"RO": 11, "AC": 12, "AM": 13, "RR": 14, "PA": 15, "AP": 16, "TO": 17, "MA": 21, "PI": 22, "CE": 23, "RN": 24,
          "PB": 25, "PE": 26, "AL": 27, "SE": 28, "BA": 29, "MG": 31, "ES": 32, "RJ": 33, "SP": 35, "PR": 41, "SC": 42,
          "RS": 43, "MS": 50, "MT": 51, "GO": 52, "DF": 53}
IBGE = "https://servicodados.ibge.gov.br/api"


def malha_svg(geo, nomes=None, passo=1.6):
    """GeoJSON dos municípios -> caminhos SVG simplificados (largura 1000)."""
    import math
    nomes = nomes or {}
    feats = geo.get("features", [])

    def poligonos(f):
        g = f.get("geometry") or {}
        return g.get("coordinates", []) if g.get("type") == "MultiPolygon" else [g.get("coordinates", [])] if g.get("type") == "Polygon" else []
    pts = [p for f in feats for poly in poligonos(f) for anel in poly for p in anel]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    kx = math.cos(math.radians((y0 + y1) / 2))
    esc = 1000 / max((x1 - x0) * kx, (y1 - y0))
    municipios = []
    for f in feats:
        pr = f.get("properties") or {}
        cod = str(pr.get("codarea") or pr.get("id") or pr.get("CD_MUN") or pr.get("geocodigo") or "")
        d = []
        for poly in poligonos(f):
            for anel in poly:
                parte, ult = [], None
                for x, y in anel:
                    q = ((x - x0) * kx * esc, (y1 - y) * esc)
                    if ult is None or abs(q[0] - ult[0]) + abs(q[1] - ult[1]) >= passo:
                        parte.append("%.0f %.0f" % q)
                        ult = q
                if len(parte) >= 3:
                    d.append("M" + "L".join(parte) + "Z")
        if d:
            municipios.append({"cod": cod, "nome": nomes.get(cod) or pr.get("name") or pr.get("NM_MUN") or pr.get("nome") or "", "d": "".join(d)})
    return {"largura": round((x1 - x0) * kx * esc), "altura": round((y1 - y0) * esc), "municipios": municipios}


def mapa_uf(uf):
    """Contorno dos municípios de um estado, já reduzido a caminhos SVG. Baixa uma vez e guarda.
    Fonte: IBGE; se o IBGE não responder, a cópia das malhas do IBGE no GitHub (geodata-br)."""
    uf = (uf or "").upper()
    if uf not in UF_COD:
        return None
    pasta = os.path.join(DADOS, "mapas")
    arq = os.path.join(pasta, "%s.json" % uf)
    guardado = ler_json(arq, None)
    if guardado and guardado.get("em", "") > (datetime.now() - timedelta(days=180)).isoformat():
        return guardado
    fontes = ["%s/v3/malhas/estados/%d?%s" % (IBGE, UF_COD[uf], urllib.parse.urlencode({
                  "formato": "application/vnd.geo+json", "qualidade": "minima", "intrarregiao": "municipio"})),
              "https://raw.githubusercontent.com/tbrugz/geodata-br/master/geojson/geojs-%d-mun.json" % UF_COD[uf]]
    geo = None
    for url in fontes:
        try:
            geo = json.loads(http_get(url, accept="application/vnd.geo+json, application/json", timeout=60).decode("utf-8"))
            if geo.get("features"):
                break
        except Exception as e:
            log("Mapa de %s indisponível em %s: %s" % (uf, url.split("/")[2], e))
            geo = None
    if not geo:
        return guardado
    try:
        nomes = {str(m["id"]): m["nome"] for m in json.loads(http_get("%s/v1/localidades/estados/%s/municipios" % (IBGE, uf),
                                                                       accept="application/json").decode("utf-8"))}
    except Exception:
        nomes = {}
    m = malha_svg(geo, nomes)
    if not m:
        return guardado
    saida = dict(m, uf=uf, em=agora_iso())
    os.makedirs(pasta, exist_ok=True)
    gravar_json(arq, saida)
    return saida


# ------------------------------------------------------------- Senha do painel
def hash_senha(senha, sal=None):
    sal = sal or os.urandom(16).hex()
    return {"sal": sal, "hash": hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), bytes.fromhex(sal), 200000).hex(), "iter": 200000}


def senha_confere(cfg, senha):
    h = cfg.get("senha")
    if not h:
        return True
    calc = hashlib.pbkdf2_hmac("sha256", str(senha or "").encode("utf-8"), bytes.fromhex(h["sal"]), int(h.get("iter", 200000))).hex()
    import hmac
    return hmac.compare_digest(calc, h["hash"])


SESSOES = os.path.join(DADOS, "sessoes.json")
TRAVA_SES = threading.Lock()


def nova_sessao():
    tok = os.urandom(24).hex()
    with TRAVA_SES:
        ses = ler_json(SESSOES, {})
        agora = datetime.now()
        ses = {k: v for k, v in ses.items() if v > agora.isoformat()}
        ses[hashlib.sha256(tok.encode()).hexdigest()] = (agora + timedelta(days=30)).isoformat()
        gravar_json(SESSOES, ses)
    return tok


def sessao_valida(tok):
    if not tok:
        return False
    with TRAVA_SES:
        return ler_json(SESSOES, {}).get(hashlib.sha256(tok.encode()).hexdigest(), "") > agora_iso()


def encerrar_sessoes(tok=None):
    with TRAVA_SES:
        ses = {} if tok is None else ler_json(SESSOES, {})
        ses.pop(hashlib.sha256((tok or "").encode()).hexdigest(), None)
        gravar_json(SESSOES, ses)


def trocar_senha(dados):
    with TRAVA_CFG:
        cfg = carregar_config()
        if cfg.get("senha") and not senha_confere(cfg, dados.get("atual")):
            raise ValueError("A senha atual não confere.")
        nova = str(dados.get("nova") or "")
        if nova and len(nova) < 4:
            raise ValueError("Use pelo menos 4 caracteres.")
        cfg["senha"] = hash_senha(nova) if nova else None
        gravar_json(CONFIG, cfg)
    encerrar_sessoes()  # quem estava entrado precisa entrar de novo


TELA_LOGIN = """<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Monitor de Mandatos · Entrar</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
background:linear-gradient(160deg,#0b2a6f,#071a45 60%,#050f2b);color:#0f1b3d}
form{background:#fff;border-radius:22px;padding:34px 30px;width:min(360px,92vw);box-shadow:0 30px 80px #0006;text-align:center}
.lg{width:56px;height:56px;border-radius:16px;background:#0b2a6f;color:#fff;display:grid;place-items:center;margin:0 auto 14px;font-size:28px}
h1{font-size:21px;margin:0 0 4px}p{margin:0 0 20px;color:#5b6684;font-size:14px}
input{width:100%;padding:13px 14px;border:1.5px solid #d5dcee;border-radius:12px;font-size:16px;outline:none}
input:focus{border-color:#2457d6;box-shadow:0 0 0 4px #2457d622}
button{width:100%;margin-top:12px;padding:13px;border:0;border-radius:12px;background:#2457d6;color:#fff;font-weight:700;font-size:15px;cursor:pointer}
.e{color:#c92a2a;font-size:13.5px;margin-top:10px;min-height:18px}</style></head><body>
<form method="post" action="/api/login"><div class="lg">🏛️</div><h1>Monitor de Mandatos</h1><p>Digite a senha do painel</p>
<input type="password" name="senha" autofocus autocomplete="current-password" aria-label="Senha" required>
<button>Entrar</button><div class="e">__ERRO__</div></form></body></html>"""


# ------------------------------------------------------------- Alerta de crise
NEGATIVAS = ["critica", "criticad", "acusa", "acusad", "denuncia", "investiga", "polemica", "escandalo", "irregular",
             "suspeit", "condenad", "multad", "repudio", "ataca", "atacad", "fake news", "mentira", "vaiad", "protesto",
             "policia federal", "ministerio publico", "mpf", "tcu", "propina", "desvio", "cassacao", "afastad",
             "inelegivel", "processad", "alvo de", "rebate", "detona", "polemic", "crise", "racha", "briga", "deboche",
             "gafe", "pede desculpa", "pedido de desculpa", "nepotismo", "funcionario fantasma", "rachadinha"]


def verificar_crise(cfg, estado, ranking):
    """Notícia negativa que cita o deputado, ou que explodiu de repente: avisa na hora, mesmo no horário de silêncio."""
    crises = estado.setdefault("crises", {})
    agora = datetime.now()
    for r in ranking:
        tit = norm(r["titulo"])
        neg = [w for w in NEGATIVAS if re.search(r"(?<![a-z0-9])" + re.escape(w), tit)]
        for dep, t in r["deputados"].items():
            if not t.get("cita"):
                continue
            pico = r.get("tendencia") == "subindo" and r.get("cobertura", 0) >= 5
            if not (neg or (r.get("delicada") and pico)):
                continue
            k = "%s|%s" % (dep, r["chave"])
            if k not in crises:
                crises[k] = {"deputado": dep, "chave": r["chave"], "titulo": r["titulo"], "link": r["link"], "fontes": r.get("fontes", []),
                             "palavras": neg[:3], "quando": agora_iso(), "cobertura": r.get("cobertura", 1)}
                notificar(cfg, estado, "crise", dep, "Possível crise: %s" % r["titulo"][:140],
                          "Notícia com tom negativo citando %s%s · %s. Veja antes que se espalhe." % (
                              dep, " (%s)" % ", ".join(neg[:3]) if neg else "", ", ".join(r.get("fontes", [])[:3])), r["link"])
            else:
                crises[k]["cobertura"] = max(crises[k].get("cobertura", 1), r.get("cobertura", 1))
            r.setdefault("crise", []).append(dep)
    limite = (agora - timedelta(days=7)).isoformat()
    for k in [k for k, v in crises.items() if v.get("quando", "") < limite]:
        del crises[k]


# ------------------------------------------------------------- Histórico de notícias (90 dias)
ARQ_NOTICIAS = os.path.join(DADOS, "noticias.json")
TRAVA_NOT = threading.Lock()


def guardar_historico(ranking):
    with TRAVA_NOT:
        h = ler_json(ARQ_NOTICIAS, {})
        agora = agora_iso()
        for r in ranking:
            v = h.get(r["chave"]) or {"primeira": agora}
            v.update(titulo=r["titulo"], link=r["link"], fontes=r.get("fontes", [])[:4], data=r.get("data") or v.get("data") or agora,
                     assuntos=r.get("assuntos", []), visto=agora, max=max(r["max"], v.get("max", 0)),
                     notas={d: max(t["nota"], (v.get("notas") or {}).get(d, 0)) for d, t in r["deputados"].items()},
                     cita=sorted({d for d, t in r["deputados"].items() if t.get("cita")} | set(v.get("cita", []))),
                     projetos=sorted({p["identificacao"] for t in r["deputados"].values() for p in t.get("projetos", [])} | set(v.get("projetos", []))),
                     base=sorted({c for t in r["deputados"].values() for c in t.get("base", [])} | set(v.get("base", []))),
                     crise=bool(r.get("crise")) or v.get("crise", False))
            h[r["chave"]] = v
        limite = (datetime.now() - timedelta(days=90)).isoformat()
        h = {k: v for k, v in h.items() if v.get("visto", "") >= limite}
        if len(h) > 8000:
            h = dict(sorted(h.items(), key=lambda kv: kv[1].get("visto", ""))[-8000:])
        gravar_json(ARQ_NOTICIAS, h)


def marcar_historico(ch, acao):
    with TRAVA_NOT:
        h = ler_json(ARQ_NOTICIAS, {})
        if ch in h:
            if acao in ("comentado", "ignorar"):
                h[ch]["acao"] = acao
            else:
                h[ch].pop("acao", None)
            gravar_json(ARQ_NOTICIAS, h)


def buscar_historico(q="", dep="", filtro="", dias=90, limite=150):
    with TRAVA_NOT:
        h = ler_json(ARQ_NOTICIAS, {})
    termos = [w for w in norm(q).split() if len(w) >= 2]
    desde = (datetime.now() - timedelta(days=int(dias or 90))).isoformat()
    saida = []
    for k, v in h.items():
        if v.get("visto", "") < desde:
            continue
        t = norm(v.get("titulo", "") + " " + " ".join(v.get("fontes", [])) + " " + " ".join(v.get("projetos", [])) + " " + " ".join(v.get("assuntos", [])))
        if termos and not all(w in t for w in termos):
            continue
        if dep and dep not in (v.get("notas") or {}):
            continue
        if filtro == "cita" and not (v.get("cita") if not dep else dep in v.get("cita", [])):
            continue
        if filtro == "projeto" and not v.get("projetos"):
            continue
        if filtro == "base" and not v.get("base"):
            continue
        if filtro == "comentado" and v.get("acao") != "comentado":
            continue
        if filtro == "crise" and not v.get("crise"):
            continue
        saida.append(dict(v, chave=k))
    saida.sort(key=lambda v: str(v.get("data") or v.get("primeira")), reverse=True)
    return {"total": len(saida), "itens": saida[:limite], "guardadas": len(h)}


# ------------------------------------------------------------- Quem mais aparece na base
def registrar_base(estado, ranking):
    bc = estado.setdefault("base_cit", {})
    for r in ranking:
        cidades = sorted({c for t in r["deputados"].values() for c in t.get("base", [])})
        if not cidades:
            continue
        v = bc.get(r["chave"]) or {"quando": agora_iso()}
        v.update(titulo=r["titulo"], link=r["link"], cidades=cidades, outros=r.get("outros", []),
                 deps=sorted(d for d, t in r["deputados"].items() if t.get("cita")))
        bc[r["chave"]] = v
    limite = (datetime.now() - timedelta(days=30)).isoformat()
    for k in [k for k, v in bc.items() if v.get("quando", "") < limite]:
        del bc[k]


def quem_aparece_base(estado, cfg):
    cont = {}
    meus = {d["nome"] for d in cfg["deputados"]}
    for v in estado.get("base_cit", {}).values():
        for nome in list(v.get("outros", [])) + list(v.get("deps", [])):
            x = cont.setdefault(nome, {"nome": nome, "n": 0, "cidades": set(), "ultima": "", "titulo": "", "link": "", "eu": nome in meus})
            x["n"] += 1
            x["cidades"].update(v.get("cidades", []))
            if v.get("quando", "") > x["ultima"]:
                x["ultima"], x["titulo"], x["link"] = v["quando"], v["titulo"], v["link"]
    saida = sorted(cont.values(), key=lambda x: (-x["n"], x["nome"]))[:15]
    for x in saida:
        x["cidades"] = sorted(x["cidades"])[:6]
    return {"lista": saida, "noticias": len(estado.get("base_cit", {}))}


# ------------------------------------------------------------- Votos por tema
def votos_por_tema(estado, cfg):
    saida = {}
    for dep in cfg["deputados"]:
        temas_dep = dep.get("temas", [])
        grupos = {}
        for v in estado.get("votos", []):
            if v["deputado"] != dep["nome"]:
                continue
            t = " " + norm(v.get("descricao", "") + " " + v.get("proposicao", "")) + " "
            achados = [nome for nome, chaves in ASSUNTOS if nome not in ("Congresso", "Esportes") and any(k in t for k in chaves)]
            achados += [capitalizar(x) for x in temas_dep if contem(t, x) and capitalizar(x) not in achados]
            for tema in achados or ["Outros temas"]:
                g = grupos.setdefault(tema, {"tema": tema, "sim": 0, "nao": 0, "outros": 0, "ausente": 0, "n": 0, "com_partido": 0, "base_partido": 0, "itens": []})
                g["n"] += 1
                chave_v = {"Sim": "sim", "Não": "nao", "Não votou": "ausente"}.get(v["voto"], "outros")
                g[chave_v] += 1
                if v.get("maioria_partido") and v["voto"] in ("Sim", "Não"):
                    g["base_partido"] += 1
                    g["com_partido"] += v["voto"] == v["maioria_partido"]
                if len(g["itens"]) < 8:
                    g["itens"].append({k: v.get(k) for k in ("data", "voto", "descricao", "proposicao", "link")})
        saida[dep["nome"]] = sorted(grupos.values(), key=lambda g: (g["tema"] == "Outros temas", -g["n"]))
    return saida


def capitalizar(s):
    return s[:1].upper() + s[1:]


# ------------------------------------------------------------- Requerimentos e indicações
TIPOS_OUTRAS = {"REQ": "Requerimento", "INC": "Indicação", "RIC": "Requerimento de informação"}


def verificar_outras(cfg, estado):
    """Requerimentos, indicações e pedidos de informação de cada um (últimos 12 meses). Uma vez por dia."""
    agora = datetime.now()
    if estado.get("outras_em", "")[:10] == agora.strftime("%Y-%m-%d"):
        return
    todas = estado.setdefault("outras", {})
    primeira = not todas
    for dep in cfg["deputados"]:
        if not dep.get("id"):
            continue
        antigas = {x["id"] for x in todas.get(dep["nome"], [])}
        lista_o = []
        for sigla in TIPOS_OUTRAS:
            try:
                itens = paginas("%s/proposicoes?%s" % (CAMARA_API, urllib.parse.urlencode({
                    "idDeputadoAutor": dep["id"], "siglaTipo": sigla, "dataApresentacaoInicio": (agora - timedelta(days=365)).strftime("%Y-%m-%d"),
                    "itens": 100, "ordem": "DESC", "ordenarPor": "id"})), 4)
            except Exception as e:
                log("ERRO nos %s de %s: %s" % (sigla, dep["nome"], e))
                lista_o += [x for x in todas.get(dep["nome"], []) if x["tipo"] == sigla]
                continue
            for p in itens:
                lista_o.append({"id": p.get("id"), "tipo": p.get("siglaTipo") or sigla, "numero": p.get("numero"), "ano": p.get("ano"),
                                "identificacao": "%s %s/%s" % (p.get("siglaTipo") or sigla, p.get("numero"), p.get("ano")),
                                "ementa": (p.get("ementa") or "")[:400], "link": link_camara(p.get("id")),
                                "visto": next((x.get("visto") for x in todas.get(dep["nome"], []) if x["id"] == p.get("id")), agora_iso())})
        lista_o.sort(key=lambda x: x.get("id") or 0, reverse=True)
        if not primeira and dep["nome"] in todas:
            novos = [x for x in lista_o if x["id"] not in antigas]
            for x in novos[:5]:
                notificar(cfg, estado, "novo", dep["nome"], "Novo %s: %s" % (TIPOS_OUTRAS.get(x["tipo"], x["tipo"]).lower(), x["identificacao"]),
                          x["ementa"][:300], x["link"])
        todas[dep["nome"]] = lista_o[:300]
    estado["outras_em"] = agora_iso()
    log("Requerimentos e indicações: " + ", ".join("%s %d" % (k, len(v)) for k, v in todas.items()))


# ------------------------------------------------------------- Agenda para o calendário (.ics)
def _ics_txt(s):
    return str(s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def agenda_ics(estado, cfg):
    linhas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Monitor de Mandatos//PT-BR", "CALSCALE:GREGORIAN",
              "X-WR-CALNAME:Monitor de Mandatos", "X-WR-TIMEZONE:America/Sao_Paulo",
              "BEGIN:VTIMEZONE", "TZID:America/Sao_Paulo", "BEGIN:STANDARD", "DTSTART:19700101T000000", "TZOFFSETFROM:-0300",
              "TZOFFSETTO:-0300", "TZNAME:-03", "END:STANDARD", "END:VTIMEZONE"]
    carimbo = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def ev(uid, inicio, titulo, desc="", local="", link="", dia_todo=False):
        try:
            d = datetime.fromisoformat(str(inicio)[:19])
        except ValueError:
            return
        linhas.extend(["BEGIN:VEVENT", "UID:%s@monitor-mandatos" % hashlib.sha1(uid.encode()).hexdigest()[:16], "DTSTAMP:" + carimbo])
        if dia_todo:
            linhas.extend(["DTSTART;VALUE=DATE:" + d.strftime("%Y%m%d"), "DTEND;VALUE=DATE:" + (d + timedelta(days=1)).strftime("%Y%m%d")])
        else:
            linhas.extend(["DTSTART;TZID=America/Sao_Paulo:" + d.strftime("%Y%m%dT%H%M%S"),
                       "DTEND;TZID=America/Sao_Paulo:" + (d + timedelta(hours=2)).strftime("%Y%m%dT%H%M%S")])
        linhas.append("SUMMARY:" + _ics_txt(titulo))
        if desc or link:
            linhas.append("DESCRIPTION:" + _ics_txt((desc + ("\n" + link if link and link.startswith("http") else "")).strip()))
        if local:
            linhas.append("LOCATION:" + _ics_txt(local))
        if link and link.startswith("http"):
            linhas.append("URL:" + link)
        linhas.append("END:VEVENT")
    for a in estado.get("agenda", []):
        ev("ag|%s|%s|%s" % (a["evento"], a["pid"], a["deputado"]), a["data"], "Na pauta: %s%s (%s)" % (a["identificacao"], " - " + a["apelido"] if a.get("apelido") else "", a["deputado"]),
           "%s · %s%s" % (a["orgao"], a["tipo"], " · Relator: " + a["relator"] if a.get("relator") else ""), a.get("local", ""), a.get("link", ""))
    for a in estado.get("relatorias", []):
        ev("rel|%s|%s" % (a["evento"], a["pid"]), a["data"], "Relatoria em pauta: %s (%s)" % (a["identificacao"], a["deputado"]), a.get("ementa", ""), a.get("local", ""), a.get("link", ""))
    for a in estado.get("reunioes", []):
        ev("reu|%s|%s" % (a["evento"], a["deputado"]), a["data"], "%s · %s (%s)" % (a["orgao"], a["tipo"], a["deputado"]), a.get("descricao", ""), a.get("local", ""), a.get("link", ""))
    for t in estado.get("tarefas", []):
        if t.get("prazo") and not t.get("feita"):
            ev("tar|" + t["id"], t["prazo"], "Tarefa: " + t["texto"], "Responsável: " + t["responsavel"] if t.get("responsavel") else "", dia_todo=True)
    for d in proximas_datas(cfg, 60):
        ev("data|%s|%s" % (d["data"], d["titulo"]), d["data"], d["titulo"], "Data importante" if d["tipo"] != "campanha" else "Campanha do mês", dia_todo=True)
    linhas.append("END:VCALENDAR")
    saida = []
    for l in linhas:  # linhas de no máximo 75 bytes, como pede o formato
        b = l.encode("utf-8")
        while len(b) > 75:
            corte = 75
            while corte > 0 and (b[corte] & 0xC0) == 0x80:
                corte -= 1
            saida.append(b[:corte])
            b = b" " + b[corte:]
        saida.append(b)
    return b"\r\n".join(saida) + b"\r\n"


# ------------------------------------------------------------- Metas da equipe
def metas_semana(estado, cfg):
    m = dict(PADRAO["metas"], **(cfg.get("metas") or {}))
    d = desempenho(estado)["d7"]
    lim = (datetime.now() - timedelta(days=7)).isoformat()
    pessoas = {n: 0 for n in cfg.get("equipe", [])}
    marcas = estado.get("marcas", {})
    for ch, r in estado.get("responsaveis", {}).items():
        mk = marcas.get(ch) or {}
        if mk.get("acao") == "comentado" and mk.get("quando", "") >= lim:
            pessoas[r["nome"]] = pessoas.get(r["nome"], 0) + 1
    return {"metas": m, "comentadas": d["comentadas"], "boas": d["boas"],
            "aproveitamento": round(100 * d["comentadas"] / d["boas"]) if d["boas"] else None, "horas": d["horas"],
            "pessoas": [{"nome": k, "comentadas": v} for k, v in sorted(pessoas.items(), key=lambda kv: -kv[1])]}


# ------------------------------------------------------------- Clipping diário (PDF às 7h)
def pasta_clipping():
    return os.path.join(pasta_relatorios(), "Clipping")


def clipping_pdf(cfg, estado, dia):
    pdf = PDF("Monitor de Mandatos · clipping de %s · gerado em %s" % (dia.strftime("%d/%m/%Y"), datetime.now().strftime("%d/%m/%Y %H:%M")))
    pdf.ret(0, pdf.A - 110, pdf.L, 110, "#0b2a6f")
    pdf.ret(0, pdf.A - 114, pdf.L, 4, "#f59f00")
    pdf.texto(pdf.M, pdf.A - 56, "Clipping do dia", 24, True, "#ffffff")
    sem = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"][dia.weekday()]
    pdf.texto(pdf.M, pdf.A - 82, "%s, %d de %s de %d" % (sem, dia.day, MESES[dia.month - 1], dia.year), 13, False, "#d6e2ff")
    pdf.y = pdf.A - 140
    ranking = estado.get("ranking", [])
    limite = (dia - timedelta(days=1, hours=7)).isoformat()
    recentes = [r for r in ranking if (r.get("data") or "")[:19] >= limite[:19] or not r.get("data")]
    crises = [c for c in estado.get("crises", {}).values() if c.get("quando", "") >= limite]
    if crises:
        pdf.secao("Atenção: possíveis crises", "#c92a2a")
        for c in crises[:8]:
            pdf.paragrafo("%s — %s (%s)" % (c["deputado"], c["titulo"], ", ".join(c.get("fontes", [])[:2])), 10, marcador="•", depois=2)
    hoje = dia.strftime("%Y-%m-%d")
    pauta = [a for a in estado.get("agenda", []) + estado.get("relatorias", []) + estado.get("reunioes", []) if str(a.get("data", ""))[:10] == hoje]
    if pauta:
        pdf.secao("Na agenda de hoje", "#0ca678")
        for a in sorted(pauta, key=lambda a: a["data"]):
            pdf.paragrafo("%s · %s · %s%s (%s)" % (a["data"][11:16], a.get("orgao", ""), a.get("identificacao") or a.get("tipo", ""),
                                                 " — relatoria" if a in estado.get("relatorias", []) else "", a["deputado"]), 10, marcador="•", depois=1)
    for dep in cfg["deputados"]:
        n = dep["nome"]
        cor = "#1d4ed8" if not norm(n).startswith("marussa") else "#7c3aed"
        meus = sorted([r for r in recentes if r["deputados"].get(n, {}).get("nota", 0) >= 40 and (
            r["deputados"][n].get("cita") or r["deputados"][n].get("projetos") or r["deputados"][n].get("temas") or r["deputados"][n].get("base"))],
            key=lambda r: -r["deputados"][n]["nota"])
        pdf.secao(n, cor)
        cita = [r for r in meus if r["deputados"][n].get("cita")]
        resto = [r for r in meus if r not in cita]
        if not meus:
            pdf.paragrafo("Nenhuma notícia relevante nas últimas 24 horas.", 10, cor="#8a92a6")
        for titulo_sec, lst in (("Citações diretas", cita[:10]), ("Ligadas a projetos, temas e base", resto[:12])):
            if not lst:
                continue
            pdf.paragrafo(titulo_sec, 11.5, True, cor, depois=2)
            for r in lst:
                t = r["deputados"][n]
                pdf.paragrafo("[%d] %s" % (t["nota"], r["titulo"]), 10, marcador="•", depois=0)
                pdf.paragrafo("%s · %s" % (", ".join(r.get("fontes", [])[:3]), " · ".join(t.get("motivos", [])[:3])), 8.5, cor="#6b7080", recuo=12, depois=3)
            pdf.y -= 4
    pdf.paragrafo("Notas de 0 a 100: o termômetro de quanto cada notícia é boa para o deputado comentar.", 8.5, cor="#8a92a6")
    return pdf.gerar()


def salvar_clipping(cfg, estado, dia):
    dados = clipping_pdf(cfg, estado, dia)
    try:
        os.makedirs(pasta_clipping(), exist_ok=True)
        with open(os.path.join(pasta_clipping(), "Clipping-%s.pdf" % dia.strftime("%Y-%m-%d")), "wb") as f:
            f.write(dados)
        antigos = sorted(x for x in os.listdir(pasta_clipping()) if x.startswith("Clipping-"))
        for x in antigos[:-60]:  # guarda os últimos 60 dias
            os.remove(os.path.join(pasta_clipping(), x))
    except Exception as e:
        log("ERRO ao guardar o clipping: %s" % e)
    return dados


def verificar_clipping(cfg, estado):
    agora = datetime.now()
    hoje = agora.strftime("%Y-%m-%d")
    if agora.hour < 7 or estado.get("clipping_feito") == hoje or not estado.get("ranking"):
        return
    salvar_clipping(cfg, estado, agora)
    estado["clipping_feito"] = hoje
    notificar(cfg, estado, "relatorio", "Equipe", "Clipping de hoje pronto",
              "As notícias das últimas 24 horas sobre os dois, em PDF. Fica guardado na pasta Relatórios/Clipping.",
              "/api/clipping?d=%s" % hoje)


# ------------------------------------------------------------- Backup automático
PASTA_BACKUP = os.path.join(BASE, "Backups")
RESTAURADO_EM = 0.0


def fazer_backup(motivo="backup"):
    os.makedirs(PASTA_BACKUP, exist_ok=True)
    nome = "%s-%s.zip" % (motivo, datetime.now().strftime("%Y-%m-%d-%H%M"))
    destino = os.path.join(PASTA_BACKUP, nome)
    with TRAVA, TRAVA_CFG, TRAVA_NOT:
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
            for arq, dentro in ((CONFIG, "config.json"), (ESTADO, "dados/estado.json"), (ARQ_NOTICIAS, "dados/noticias.json")):
                if os.path.exists(arq):
                    z.write(arq, dentro)
            if os.path.isdir(FOTOS):
                for f in os.listdir(FOTOS):
                    if f.startswith("escolhida_"):
                        z.write(os.path.join(FOTOS, f), "dados/fotos/" + f)
    automaticos = sorted(x for x in os.listdir(PASTA_BACKUP) if x.startswith("backup-") and x.endswith(".zip"))
    for x in automaticos[:-14]:  # guarda os 14 mais novos
        os.remove(os.path.join(PASTA_BACKUP, x))
    log("Backup feito: %s" % nome)
    return nome


def lista_backups():
    if not os.path.isdir(PASTA_BACKUP):
        return []
    saida = []
    for x in sorted(os.listdir(PASTA_BACKUP), reverse=True):
        if re.match(r"^[a-z-]+-\d{4}-\d{2}-\d{2}-\d{4}\.zip$", x):
            st = os.stat(os.path.join(PASTA_BACKUP, x))
            saida.append({"nome": x, "tamanho": st.st_size, "quando": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                          "automatico": x.startswith("backup-")})
    return saida[:40]


def restaurar_backup(nome):
    if not re.match(r"^[a-z-]+-\d{4}-\d{2}-\d{2}-\d{4}\.zip$", str(nome or "")):
        raise ValueError("backup inválido")
    arq = os.path.join(PASTA_BACKUP, nome)
    if not os.path.exists(arq):
        raise ValueError("backup não encontrado")
    with zipfile.ZipFile(arq) as z:
        nomes = set(z.namelist())
        if "config.json" not in nomes:
            raise ValueError("o arquivo não é um backup do monitor")
        json.loads(z.read("config.json").decode("utf-8"))
        fazer_backup("antes-de-restaurar")
        with TRAVA, TRAVA_CFG, TRAVA_NOT:
            for dentro, arq_dest in (("config.json", CONFIG), ("dados/estado.json", ESTADO), ("dados/noticias.json", ARQ_NOTICIAS)):
                if dentro in nomes:
                    tmp = arq_dest + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write(z.read(dentro))
                    os.replace(tmp, arq_dest)
            for dentro in nomes:
                m = re.match(r"^dados/fotos/(escolhida_\d+)$", dentro)
                if m:
                    os.makedirs(FOTOS, exist_ok=True)
                    with open(os.path.join(FOTOS, m.group(1)), "wb") as f:
                        f.write(z.read(dentro))
    global RESTAURADO_EM
    RESTAURADO_EM = time.time()
    log("Backup restaurado: %s" % nome)


def verificar_backup(cfg, estado):
    hoje = datetime.now().strftime("%Y-%m-%d")
    if estado.get("backup_feito") == hoje:
        return
    fazer_backup()  # o estado.json já foi gravado no passo anterior
    estado["backup_feito"] = hoje


# ------------------------------------------------------------- Relatório do mês (PDF)
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
_HELV = ([278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 +
         [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
          667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556,
          278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334,
          260, 334, 584])


def _larg(txt, tam, negrito=False):
    t = 0
    for c in txt:
        b = unicodedata.normalize("NFKD", c)[:1] or c
        o = ord(b)
        t += _HELV[o - 32] if 32 <= o <= 126 else 556
    return t * tam / 1000 * (1.07 if negrito else 1)


def _cor(h):
    h = h.lstrip("#")
    return " ".join("%.3f" % (int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))


class PDF:
    """PDF simples (A4, Helvetica), sem bibliotecas extras: texto com quebra de linha, faixas e barras."""
    L, A, M = 595.0, 842.0, 48.0

    def __init__(self, rodape=""):
        self.paginas, self.rodape = [], rodape
        self.nova_pagina()

    def nova_pagina(self):
        self.c = []
        self.paginas.append(self.c)
        self.y = self.A - self.M

    def _txt(self, s):
        b = s.encode("cp1252", "replace")
        return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    def texto(self, x, y, s, tam=10, negrito=False, cor="#13151b"):
        self.c.append(b"BT /F%d %.1f Tf %s rg %.1f %.1f Td (" % (2 if negrito else 1, tam, _cor(cor).encode(), x, y)
                      + self._txt(s) + b") Tj ET")

    def ret(self, x, y, l, a, cor):
        self.c.append(b"%s rg %.1f %.1f %.1f %.1f re f" % (_cor(cor).encode(), x, y, l, a))

    def espaco(self, h):
        if self.y - h < self.M + 20:
            self.nova_pagina()
            return True
        return False

    def linhas(self, s, tam, negrito, largura):
        saida, atual = [], ""
        for w in str(s).split():
            t = (atual + " " + w).strip()
            if _larg(t, tam, negrito) > largura and atual:
                saida.append(atual)
                atual = w
            else:
                atual = t
        if atual:
            saida.append(atual)
        return saida or [""]

    def paragrafo(self, s, tam=10, negrito=False, cor="#13151b", recuo=0, depois=4, marcador=""):
        largura = self.L - 2 * self.M - recuo - (10 if marcador else 0)
        for i, l in enumerate(self.linhas(s, tam, negrito, largura)):
            self.espaco(tam * 1.4)
            self.y -= tam * 1.35
            if marcador and i == 0:
                self.texto(self.M + recuo, self.y, marcador, tam, True, "#1d5fe0")
            self.texto(self.M + recuo + (10 if marcador else 0), self.y, l, tam, negrito, cor)
        self.y -= depois

    def secao(self, s, cor="#0b2a6f"):
        self.espaco(60)
        self.y -= 14
        self.ret(self.M, self.y - 6, 4, 20, cor)
        self.texto(self.M + 12, self.y, s, 14, True, cor)
        self.y -= 14

    def barra(self, rotulo, pct, cor, extra=""):
        self.espaco(26)
        self.y -= 18
        self.texto(self.M, self.y, rotulo, 10, False, "#4b5368")
        x, l = self.M + 170, 230
        self.ret(x, self.y - 2, l, 10, "#e6ebf5")
        if pct:
            self.ret(x, self.y - 2, l * min(100, pct) / 100, 10, cor)
        self.texto(x + l + 10, self.y, ("%d%%" % pct if pct is not None else "—") + (" " + extra if extra else ""), 10, True)

    def gerar(self):
        objs = [b"<< /Type /Catalog /Pages 2 0 R >>", None,
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
        kids, total = [], len(self.paginas)
        for i, c in enumerate(self.paginas):
            self.c = c
            self.texto(self.M, 26, self.rodape, 8, False, "#8a92a6")
            self.texto(self.L - self.M - 60, 26, "Página %d de %d" % (i + 1, total), 8, False, "#8a92a6")
            corpo = b"\n".join(c)
            objs.append(b"<< /Length %d >>\nstream\n" % len(corpo) + corpo + b"\nendstream")
            objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents %d 0 R >>" % len(objs))
            kids.append(len(objs))
        objs[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), total)
        saida, offs = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for n, o in enumerate(objs, 1):
            offs.append(len(saida))
            saida += b"%d 0 obj\n" % n + o + b"\nendobj\n"
        xref = len(saida)
        saida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
        saida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
        return bytes(saida)


def _dm(iso):
    try:
        return datetime.fromisoformat(str(iso)[:19]).strftime("%d/%m")
    except Exception:
        return str(iso)[:10]


def relatorio_mes(cfg, estado, ano, mes):
    """Relatório do mês em PDF: projetos que andaram, votações, presença, discursos, relatorias, emendas e pautas."""
    pref = "%04d-%02d" % (ano, mes)
    nome_mes = "%s de %d" % (MESES[mes - 1], ano)
    pdf = PDF("Monitor de Mandatos · relatório de %s · gerado em %s" % (nome_mes, datetime.now().strftime("%d/%m/%Y %H:%M")))
    pdf.ret(0, pdf.A - 120, pdf.L, 120, "#0b2a6f")
    pdf.ret(0, pdf.A - 124, pdf.L, 4, "#22c55e")
    pdf.texto(pdf.M, pdf.A - 58, "Monitor de Mandatos", 24, True, "#ffffff")
    pdf.texto(pdf.M, pdf.A - 84, "Relatório de %s" % nome_mes, 15, False, "#d6e2ff")
    pdf.texto(pdf.M, pdf.A - 104, " e ".join(d["nome"] for d in cfg["deputados"]), 10, False, "#b9c9f0")
    pdf.y = pdf.A - 150
    projetos = list(estado.get("projetos", {}).values())
    votos = [v for v in estado.get("votos", []) if v["data"][:7] == pref]
    disc = [d for d in estado.get("discursos", []) if d["data"][:7] == pref]
    rels = [r for r in estado.get("relatorias_hist", {}).values() if str(r.get("data", ""))[:7] == pref]
    for dep in cfg["deputados"]:
        n = dep["nome"]
        cor = "#1d4ed8" if not norm(n).startswith("marussa") else "#7c3aed"
        sub = [x for x in [dep.get("partido"), dep.get("uf")] if x]
        pdf.secao("%s%s" % (n, " (%s)" % "-".join(sub) if sub else ""), cor)
        vs = [v for v in votos if v["deputado"] == n]
        votou = [v for v in vs if v["voto"] not in ("Não votou", "")]
        andou = []
        for p in projetos:
            if p.get("deputado") != n:
                continue
            ev = [h for h in (p.get("historico") or []) if str(h.get("data", ""))[:7] == pref]
            ev += [dict(h, orgao="Senado") for h in ((p.get("senado") or {}).get("eventos") or []) if str(h.get("data", ""))[:7] == pref]
            if ev:
                ev.sort(key=lambda h: str(h.get("data")), reverse=True)
                andou.append((p, ev))
        dn = [d for d in disc if d["deputado"] == n]
        rn = [r for r in rels if r["deputado"] == n]
        pdf.paragrafo("Resumo do mês: %d projeto(s) com movimentação, presença em %d de %d votações nominais no plenário, "
                      "%d discurso(s) e %d relatoria(s) em pauta." % (len(andou), len(votou), len(vs), len(dn), len(rn)), 10.5, False, "#4b5368", depois=6)
        al = [v for v in vs if v.get("maioria_partido") and v["voto"] in ("Sim", "Não")]
        pdf.barra("Presença nas votações", round(100 * len(votou) / len(vs)) if vs else None, cor, "(%d de %d)" % (len(votou), len(vs)) if vs else "")
        if al:
            pdf.barra("Votou com a maioria do partido", round(100 * sum(1 for v in al if v["voto"] == v["maioria_partido"]) / len(al)), "#0ca678", "(%d votação%s)" % (len(al), "" if len(al) == 1 else "ões"))
        pdf.y -= 8
        pdf.paragrafo("Projetos que andaram", 11.5, True, cor, depois=2)
        if andou:
            for p, ev in andou[:15]:
                nome_p = p.get("identificacao", "") + (" (%s)" % p["apelido"] if p.get("apelido") else "")
                pdf.paragrafo("%s: %d movimentação(ões). Última em %s%s: %s" % (nome_p, len(ev), _dm(ev[0].get("data")),
                              " · " + ev[0]["orgao"] if ev[0].get("orgao") else "", ev[0].get("texto", "")), 9.5, marcador="•", depois=1)
        else:
            pdf.paragrafo("Nenhum projeto acompanhado teve movimentação no mês.", 9.5, cor="#8a92a6")
        pdf.y -= 4
        pdf.paragrafo("Votações nominais no plenário", 11.5, True, cor, depois=2)
        if vs:
            pdf.paragrafo("Sim: %d · Não: %d · Outros: %d · Não votou: %d" % (
                sum(1 for v in vs if v["voto"] == "Sim"), sum(1 for v in vs if v["voto"] == "Não"),
                sum(1 for v in votou if v["voto"] not in ("Sim", "Não")), len(vs) - len(votou)), 9.5, cor="#4b5368", depois=2)
            for v in vs[:12]:
                pdf.paragrafo("%s · %s%s — voto: %s" % (_dm(v["data"]), v["proposicao"] + " · " if v.get("proposicao") else "",
                                                 v["descricao"][:180], v["voto"]), 9.5, marcador="•", depois=1)
        else:
            pdf.paragrafo("Nenhuma votação nominal registrada no mês.", 9.5, cor="#8a92a6")
        pdf.y -= 4
        pdf.paragrafo("Discursos", 11.5, True, cor, depois=2)
        for d in dn[:6]:
            pdf.paragrafo("%s · %s: %s" % (_dm(d["data"]), d.get("fase") or d.get("tipo") or "Plenário", d.get("sumario", "")[:300]), 9.5, marcador="•", depois=1)
        if not dn:
            pdf.paragrafo("Nenhum discurso no plenário no mês.", 9.5, cor="#8a92a6")
        if rn:
            pdf.y -= 4
            pdf.paragrafo("Relatorias em pauta", 11.5, True, cor, depois=2)
            for r in rn[:10]:
                pdf.paragrafo("%s · %s · %s: %s" % (_dm(r["data"]), r.get("orgao", ""), r["identificacao"], r.get("ementa", "")[:200]), 9.5, marcador="•", depois=1)
        notas = []
        for k, lst in (estado.get("anotacoes") or {}).items():
            if not k.startswith(n + "|"):
                continue
            pj = (estado.get("projetos") or {}).get(k, {})
            notas += [(a, pj.get("identificacao") or k.split("|", 1)[1]) for a in lst if a.get("quando", "")[:7] == pref]
        if notas:
            pdf.y -= 4
            pdf.paragrafo("Anotações da equipe nos projetos", 11.5, True, cor, depois=2)
            for a, ident in sorted(notas, key=lambda x: x[0]["quando"])[:15]:
                pdf.paragrafo("%s · %s: %s%s" % (_dm(a["quando"]), ident, a["texto"][:300], " (%s)" % a["autor"] if a.get("autor") else ""),
                              9.5, marcador="•", depois=1)
        em = (estado.get("emendas") or {}).get(n)
        if em and em.get("anos"):
            pdf.y -= 4
            pdf.paragrafo("Emendas parlamentares (Portal da Transparência)", 11.5, True, cor, depois=2)
            for a, x in sorted(em["anos"].items(), reverse=True):
                pdf.paragrafo("%s: R$ %s empenhados, R$ %s pagos (%d emendas)" % (a, moeda(x["empenhado"]), moeda(x["pago"]), x["n"]), 9.5, marcador="•", depois=1)
        pdf.y -= 6
    boas = [b for b in estado.get("pautas_boas", {}).values() if b.get("visto", "")[:7] == pref]
    com = [b for b in boas if b.get("acao") == "comentado"]
    pdf.secao("Pautas aproveitadas pela equipe")
    pdf.paragrafo("%d notícias ótimas para comentar (termômetro 70 ou mais) apareceram no mês; %d foram comentadas%s." % (
        len(boas), len(com), " (%d%%)" % round(100 * len(com) / len(boas)) if boas else ""), 10, cor="#4b5368")
    for b in com[:12]:
        pdf.paragrafo(b["titulo"], 9.5, marcador="•", depois=1)
    return pdf.gerar()


def pasta_relatorios():
    return os.path.join(BASE, "Relatórios")


def salvar_relatorio_mes(cfg, estado, ano, mes):
    dados = relatorio_mes(cfg, estado, ano, mes)
    try:
        os.makedirs(pasta_relatorios(), exist_ok=True)
        with open(os.path.join(pasta_relatorios(), "Relatorio-%04d-%02d.pdf" % (ano, mes)), "wb") as f:
            f.write(dados)
    except Exception as e:
        log("ERRO ao guardar o relatório: %s" % e)
    return dados


def verificar_relatorio_mes(cfg, estado):
    """No começo de cada mês, gera sozinho o PDF do mês anterior (se o programa já estava ligado naquele mês)."""
    hoje = datetime.now()
    ant = (hoje.replace(day=1) - timedelta(days=1))
    pref = ant.strftime("%Y-%m")
    estado.setdefault("instalado_em", agora_iso())
    if estado.get("relatorio_mes_feito") == pref or estado["instalado_em"] >= hoje.replace(day=1).isoformat():
        return
    salvar_relatorio_mes(cfg, estado, ant.year, ant.month)
    estado["relatorio_mes_feito"] = pref
    notificar(cfg, estado, "relatorio", "Equipe", "Relatório de %s pronto" % MESES[ant.month - 1],
              "PDF com projetos, votações, presença, discursos e pautas do mês. Também fica guardado na pasta Relatórios.",
              "/api/relatorio-mes?m=%s" % pref)


# ------------------------------------------------------------- Atualização
def versao_tupla(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3]) or (0,)


def plataforma():
    return "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "outro"


def pode_instalar():
    """Só o programa instalado (com o Python que vem junto) se atualiza sozinho: Windows ou Mac."""
    if plataforma() == "windows":
        return os.path.exists(os.path.join(BASE, "python", "pythonw.exe"))
    if plataforma() == "mac":
        return os.path.exists(os.path.join(BASE, "python", "bin", "python3"))
    return False


MINUTOS_ATUALIZACAO = 5  # de quanto em quanto tempo procura versão nova no GitHub
TRAVA_ATU = threading.Lock()


def arquivo_versao():
    return os.path.join(DADOS, "versao.json")  # estado da atualização, separado do estado.json (o ciclo não sobrescreve)


def procurar_atualizacao(estado, forcar=False):
    """Lê o atualizacao.json publicado no repositório (versão, notas, link do instalador e SHA-256)."""
    if not forcar and estado.get("atualizacao_em", "") > (datetime.now() - timedelta(minutes=MINUTOS_ATUALIZACAO - 1)).isoformat():
        return estado.get("atualizacao")
    estado["atualizacao_em"] = agora_iso()
    r, repo, erro = None, None, None
    for repo in [x for x in REPOS_ATUALIZACAO if re.match(r"^[\w.-]+/[\w.-]+$", x)]:
        try:  # o primeiro que responder vale (um repositório privado ou que ainda não existe dá erro e passa para o próximo)
            url = "https://raw.githubusercontent.com/%s/main/atualizacao.json?t=%d" % (repo, time.time())
            r = json.loads(http_get(url, accept="application/json").decode("utf-8-sig"))
            break
        except Exception as e:
            erro = e
    if r is None:
        raise RuntimeError("não consegui ler a versão publicada: %s" % erro)
    versao = str(r.get("versao") or "")
    if plataforma() == "mac":  # o Mac tem instalador próprio, descrito em "mac"
        r = dict(r.get("mac") or {}, versao=versao, notas=r.get("notas"), data=r.get("data"))
    link, sha = str(r.get("url") or ""), str(r.get("sha256") or "").lower()
    confiavel = link.startswith(("https://raw.githubusercontent.com/%s/" % repo, "https://github.com/%s/" % repo))
    if confiavel and re.match(r"^[0-9a-f]{64}$", sha) and versao_tupla(versao) > versao_tupla(VERSAO):
        estado["atualizacao"] = {"versao": versao, "notas": str(r.get("notas") or "")[:1500], "url": link,
                                 "sha256": sha, "publicada": str(r.get("data") or "")}
        log("Atualização disponível: versão %s" % versao)
    else:
        estado.pop("atualizacao", None)
    return estado.get("atualizacao")


def instalar_atualizacao(info):
    """Baixa o instalador novo, confere a assinatura SHA-256 e roda em modo silencioso na mesma pasta.
    O instalador desliga este monitor, troca os arquivos e liga o monitor de novo."""
    if not pode_instalar():
        raise RuntimeError("a atualização automática só funciona no programa instalado (Windows ou Mac)")
    dados = http_get(info["url"], timeout=180)
    if hashlib.sha256(dados).hexdigest() != info["sha256"]:
        raise RuntimeError("o arquivo baixado não confere com a versão publicada; atualização cancelada")
    pasta = os.path.join(DADOS, "atualizacao")
    os.makedirs(pasta, exist_ok=True)
    log("Instalando a versão %s..." % info["versao"])
    if plataforma() == "mac":  # zip com o Instalar.command: roda em silêncio, na mesma pasta
        destino = os.path.join(pasta, "mac-%s" % info["versao"])
        with zipfile.ZipFile(__import__("io").BytesIO(dados)) as z:
            z.extractall(destino)
        script = next(os.path.join(r, "Instalar.command") for r, _, fs in os.walk(destino) if "Instalar.command" in fs)
        subprocess.Popen(["/bin/bash", script], env=dict(os.environ, SILENCIOSO="1", DESTINO=BASE),
                         start_new_session=True, close_fds=True,
                         stdout=open(os.path.join(DADOS, "atualizacao.log"), "ab"), stderr=subprocess.STDOUT)
        sair_para_atualizar()
        return
    exe = os.path.join(pasta, "Instalar-%s.exe" % info["versao"])
    with open(exe, "wb") as f:
        f.write(dados)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([exe, "/S", "/D=" + BASE], creationflags=flags, close_fds=True)  # /D precisa ser o último
    sair_para_atualizar()


def sair_para_atualizar():
    """Fecha este monitor logo depois de chamar o instalador, para liberar os arquivos.
    O instalador liga a versão nova no fim (e o Windows/Mac religam no próximo login, se algo der errado)."""
    log("Fechando para a atualização terminar.")
    threading.Timer(2.0, lambda: os._exit(0)).start()


def verificar_atualizacao(forcar=False, instalar=None):
    """Procura versão nova e, se a atualização automática estiver ligada, instala na hora.
    Se uma instalação não pegar (o programa continua na versão antiga), tenta de novo depois de 30 min, até 6 vezes."""
    with TRAVA_ATU:
        ev = ler_json(arquivo_versao(), {})
        info = procurar_atualizacao(ev, forcar=forcar)
        gravar_json(arquivo_versao(), ev)
        if not info or not pode_instalar():
            return info
        if instalar is None:
            instalar = carregar_config().get("atualizacao", {}).get("automatica", True)
        if not instalar:
            return info
        t = ev.setdefault("tentativas", {}).get(info["versao"], {"n": 0, "em": ""})
        if not forcar and (t["n"] >= 6 or t["em"] > (datetime.now() - timedelta(minutes=30)).isoformat()):
            return info
        ev["tentativas"][info["versao"]] = {"n": t["n"] + 1, "em": agora_iso()}
        gravar_json(arquivo_versao(), ev)
    instalar_atualizacao(info)  # se o download falhar ou não conferir, tenta de novo na próxima vez
    return info


def laco_atualizacao():
    time.sleep(20)  # deixa o painel subir primeiro
    while True:
        try:
            verificar_atualizacao()
        except Exception as e:
            log("ERRO ao procurar atualização: %s" % e)
        time.sleep(60 * MINUTOS_ATUALIZACAO)


# --------------------------------------------------------------------- Ciclo
def ciclo():
    if RODANDO.is_set():
        return
    RODANDO.set()
    inicio = time.time()
    try:
        cfg = carregar_config()
        with TRAVA:
            estado = ler_json(ESTADO, {})
        for passo in (verificar_projetos, verificar_comissoes, verificar_agenda, verificar_mandato, verificar_comparativo,
                      verificar_emendas, verificar_noticias, verificar_relatorio_mes, verificar_contatos,
                      verificar_parados, verificar_datas, verificar_tarefas, verificar_outras, verificar_clipping,
                      verificar_backup):
            try:
                passo(cfg, estado)
            except Exception as e:
                log("ERRO em %s: %s" % (passo.__name__, e))
            if RESTAURADO_EM > inicio:  # um backup foi restaurado no meio: não grava por cima
                log("Verificação interrompida: backup restaurado")
                return
            with TRAVA:  # junta com o que o painel marcou como lido nesse meio tempo
                atual = ler_json(ESTADO, {})
                lidas = {n["id"] for n in atual.get("notificacoes", []) if n.get("lida")}
                for n in estado.get("notificacoes", []):
                    n["lida"] = n["lida"] or n["id"] in lidas
                estado["marcas"] = atual.get("marcas", {})  # marcações feitas no painel durante a verificação
                for c in ("responsaveis", "anotacoes", "tarefas", "aprendizado"):  # coisas que só o painel muda
                    estado[c] = atual.get(c, {} if c != "tarefas" else [])
                for k, v in atual.get("pautas_boas", {}).items():
                    if k in estado.get("pautas_boas", {}):
                        for c in ("acao", "acao_em"):
                            if c in v:
                                estado["pautas_boas"][k][c] = v[c]
                            else:
                                estado["pautas_boas"][k].pop(c, None)
                estado["atualizado_em"] = agora_iso()
                gravar_json(ESTADO, estado)
    finally:
        RODANDO.clear()


def desempenho(estado):
    """Pautas boas (termômetro 70+) que apareceram, quantas foram comentadas e em quanto tempo."""
    agora = datetime.now()
    boas = list(estado.get("pautas_boas", {}).values())
    saida = {}
    for dias in (7, 30):
        lim = (agora - timedelta(days=dias)).isoformat()
        b = [x for x in boas if x["visto"] >= lim]
        com = [x for x in b if x.get("acao") == "comentado"]
        horas = []
        for x in com:
            try:
                horas.append((datetime.fromisoformat(x["acao_em"]) - datetime.fromisoformat(x["visto"])).total_seconds() / 3600)
            except Exception:
                pass
        saida["d%d" % dias] = {"boas": len(b), "comentadas": len(com), "ignoradas": sum(1 for x in b if x.get("acao") == "ignorar"),
                               "horas": round(sum(horas) / len(horas), 1) if horas else None}
    dias14 = []
    for i in range(13, -1, -1):
        d = (agora - timedelta(days=i)).strftime("%Y-%m-%d")
        dia = [x for x in boas if x["visto"][:10] == d]
        dias14.append({"dia": d, "boas": len(dia), "comentadas": sum(1 for x in dia if x.get("acao") == "comentado")})
    saida["dias"] = dias14
    saida["comentadas_lista"] = sorted([{"titulo": x["titulo"], "quando": x.get("acao_em", "")} for x in boas if x.get("acao") == "comentado"],
                                       key=lambda x: x["quando"], reverse=True)[:20]
    return saida


def relatorios_disponiveis(e):
    """Meses que dá para gerar: o atual e os anteriores desde que o programa foi instalado (até 6)."""
    hoje = datetime.now().replace(day=1)
    desde = (e.get("instalado_em") or agora_iso())[:7]
    saida, d = [], hoje
    for _ in range(6):
        pref = d.strftime("%Y-%m")
        if pref < desde and saida:
            break
        saida.append({"mes": pref, "nome": "%s de %d" % (MESES[d.month - 1], d.year),
                      "pronto": os.path.exists(os.path.join(pasta_relatorios(), "Relatorio-%s.pdf" % pref))})
        d = (d - timedelta(days=1)).replace(day=1)
    return saida


def atualizacao_pendente():
    a = ler_json(arquivo_versao(), {}).get("atualizacao")
    return a if versao_tupla((a or {}).get("versao")) > versao_tupla(VERSAO) else None


def dados_painel():
    cfg = carregar_config()
    with TRAVA:
        e = ler_json(ESTADO, {})
    projetos = []
    for k, p in e.get("projetos", {}).items():
        p.pop("texto", None)
        p.pop("assinatura", None)
        p["k"] = k
        p["dias_parado"] = dias_parado(p)
        p["contatos"] = contatos_do_projeto(e, p)
        projetos.append(p)
    return {"deputados": [{"nome": d["nome"], "temas": d.get("temas", []), "encontrado": bool(d.get("id")),
                           "partido": d.get("partido", ""), "uf": d.get("uf", "")} for d in cfg["deputados"]],
            "projetos": projetos, "ranking": e.get("ranking", []), "notificacoes": e.get("notificacoes", [])[:150],
            "agenda": e.get("agenda", []), "votos": e.get("votos", [])[:120], "discursos": e.get("discursos", [])[:40],
            "participacao": participacao(e, [d["nome"] for d in cfg["deputados"]]),
            "comparativo": comparativo(e, cfg), "relatorias": e.get("relatorias", []), "reunioes": e.get("reunioes", []),
            "comissoes": e.get("comissoes", {}), "responsaveis": e.get("responsaveis", {}), "equipe": cfg.get("equipe", []),
            "emendas": {k: dict(v, lista=v.get("lista", [])[:40]) for k, v in (e.get("emendas") or {}).items()},
            "emendas_chave": bool(cfg.get("transparencia_chave")), "emendas_erro": e.get("emendas_erro", ""),
            "emendas_em": e.get("emendas_em", ""), "anotacoes": e.get("anotacoes", {}), "tarefas": e.get("tarefas", []),
            "datas": proximas_datas(cfg), "temas_semana": temas_semana(e),
            "crises": sorted([c for c in e.get("crises", {}).values() if c.get("quando", "") >= (datetime.now() - timedelta(hours=48)).isoformat()],
                             key=lambda c: c["quando"], reverse=True),
            "outras": e.get("outras", {}), "votos_tema": votos_por_tema(e, cfg), "base_quem": quem_aparece_base(e, cfg),
            "metas": metas_semana(e, cfg), "backups": lista_backups()[:10], "clipping_hoje": e.get("clipping_feito", ""), "tem_senha": bool(cfg.get("senha")),
            "aprendizado_n": sum(sum(v) for v in (e.get("aprendizado") or {}).get("ass", {}).values()),
            "relatorios_mes": relatorios_disponiveis(e), "desempenho": desempenho(e), "atualizacao": atualizacao_pendente(), "auto_atualizar": pode_instalar(), "marcas": e.get("marcas", {}), "alertas": cfg.get("alertas", PADRAO["alertas"]),
            "atualizado_em": e.get("atualizado_em", ""), "noticias_em": e.get("noticias_em", ""),
            "rodando": RODANDO.is_set(), "intervalo_minutos": cfg.get("intervalo_minutos", 30), "versao": VERSAO}


FOTOS = os.path.join(DADOS, "fotos")
TIPOS_IMG = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp"}


def tipo_img(dados):
    return next((t for m, t in TIPOS_IMG.items() if dados.startswith(m)), None)


def foto(n):
    """Foto do deputado n: a escolhida pelo usuário ou a oficial (baixada uma vez e guardada)."""
    cfg = carregar_config()
    if not 0 <= n < len(cfg["deputados"]):
        return None
    os.makedirs(FOTOS, exist_ok=True)
    for nome in ("escolhida_%d" % n, "oficial2_%d" % n):
        c = os.path.join(FOTOS, nome)
        if os.path.exists(c):
            with open(c, "rb") as f:
                return f.read()
    dep = cfg["deputados"][n]
    if not dep.get("id"):
        return None
    melhor = b""
    for url in ("https://www.camara.leg.br/internet/deputado/bandep/pagina_do_deputado/%s.jpg",  # foto grande
                "https://www.camara.leg.br/internet/deputado/bandep/%s.jpg"):                     # foto pequena
        try:
            dados = http_get(url % dep["id"])
            if tipo_img(dados) and len(dados) > len(melhor):
                melhor = dados
        except Exception as e:
            log("Foto de %s indisponível em %s: %s" % (dep["nome"], url.split("/")[-2], e))
    if melhor:
        with open(os.path.join(FOTOS, "oficial2_%d" % n), "wb") as f:
            f.write(melhor)
        return melhor
    return None


class Painel(BaseHTTPRequestHandler):
    def _env(self, corpo, tipo="application/json; charset=utf-8", status=200, cabecalhos=()):
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        for k, v in cabecalhos:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corpo)

    def _token(self):
        for parte in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = parte.strip().partition("=")
            if k == "monitor_sessao":
                return v
        return ""

    def _barrado(self):
        """Com senha ligada, só entra quem já fez login neste navegador."""
        if not carregar_config().get("senha") or sessao_valida(self._token()):
            return False
        if self.path.startswith("/api/"):
            self._env(b'{"erro":"senha"}', status=401)
        else:
            self._env(TELA_LOGIN.replace("__ERRO__", "").encode("utf-8"), "text/html; charset=utf-8")
        return True

    def _login(self):
        tam = min(int(self.headers.get("Content-Length") or 0), 10000)
        corpo = self.rfile.read(tam).decode("utf-8", "replace")
        senha = urllib.parse.parse_qs(corpo).get("senha", [""])[0]
        time.sleep(0.6)  # atrapalha quem tenta adivinhar
        if not senha_confere(carregar_config(), senha):
            log("Senha errada no painel")
            return self._env(TELA_LOGIN.replace("__ERRO__", "Senha incorreta. Tente de novo.").encode("utf-8"), "text/html; charset=utf-8", status=401)
        tok = nova_sessao()
        self._env(b"", "text/html; charset=utf-8", 303, [("Location", "/"),
                  ("Set-Cookie", "monitor_sessao=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (tok, 30 * 86400))])

    def do_GET(self):
        if self._barrado():
            return
        m = re.match(r"/api/mapa\?uf=([A-Za-z]{2})", self.path)
        if m:
            mp = mapa_uf(m.group(1))
            return self._env(json.dumps(mp or {}, ensure_ascii=False).encode(), status=200 if mp else 404)
        if self.path.startswith("/api/agenda.ics"):
            with TRAVA:
                e = ler_json(ESTADO, {})
            corpo = agenda_ics(e, carregar_config())
            return self._env(corpo, "text/calendar; charset=utf-8", cabecalhos=[("Content-Disposition", 'attachment; filename="agenda-mandatos.ics"')])
        if self.path.startswith("/api/historico"):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            g = lambda k: (q.get(k) or [""])[0]
            return self._env(json.dumps(buscar_historico(g("q"), g("dep"), g("filtro"), g("dias") or 90), ensure_ascii=False).encode())
        m = re.match(r"/api/clipping\?d=(\d{4}-\d{2}-\d{2})", self.path)
        if m:
            arq = os.path.join(pasta_clipping(), "Clipping-%s.pdf" % m.group(1))
            if os.path.exists(arq):
                with open(arq, "rb") as f:
                    dados = f.read()
            else:
                with TRAVA:
                    e = ler_json(ESTADO, {})
                dados = clipping_pdf(carregar_config(), e, datetime.strptime(m.group(1), "%Y-%m-%d"))
            return self._env(dados, "application/pdf", cabecalhos=[("Content-Disposition", 'inline; filename="Clipping-%s.pdf"' % m.group(1))])
        if self.path.startswith("/api/clipping-agora"):
            with TRAVA:
                e = ler_json(ESTADO, {})
            dados = salvar_clipping(carregar_config(), e, datetime.now())
            return self._env(dados, "application/pdf", cabecalhos=[("Content-Disposition", 'inline; filename="Clipping-%s.pdf"' % datetime.now().strftime("%Y-%m-%d"))])
        m = re.match(r"/api/backup\?n=([A-Za-z0-9.-]+)", self.path)
        if m and any(b["nome"] == m.group(1) for b in lista_backups()):
            with open(os.path.join(PASTA_BACKUP, m.group(1)), "rb") as f:
                return self._env(f.read(), "application/zip", cabecalhos=[("Content-Disposition", 'attachment; filename="%s"' % m.group(1))])
        if self.path in ("/", "/index.html"):
            with open(PAINEL, "rb") as f:
                return self._env(f.read(), "text/html; charset=utf-8")
        if self.path.startswith("/api/config"):
            return self._env(json.dumps(config_para_tela(), ensure_ascii=False).encode())
        if self.path.startswith("/api/exportar"):
            with TRAVA_CFG:
                cfg = carregar_config()
            for d in cfg["deputados"]:  # leva só o que foi configurado à mão (os de autoria entram sozinhos)
                d["projetos"] = [p for p in d["projetos"] if not p.get("automatico") or p.get("apelido") or p.get("palavras_chave")]
            cfg.pop("senha", None)  # a senha não vai junto
            corpo = json.dumps(dict(cfg, exportado_em=agora_iso(), versao=VERSAO), ensure_ascii=False, indent=1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="configuracoes-termometro.json"')
            self.end_headers()
            return self.wfile.write(corpo)
        if self.path.startswith("/api/dados"):
            return self._env(json.dumps(dados_painel(), ensure_ascii=False).encode())
        m = re.match(r"/api/relatorio-mes\?m=(\d{4})-(\d{2})", self.path)
        if m:
            ano, mes = int(m.group(1)), int(m.group(2))
            if not 1 <= mes <= 12:
                return self._env(b"{}", status=400)
            with TRAVA:
                e = ler_json(ESTADO, {})
            dados = salvar_relatorio_mes(carregar_config(), e, ano, mes)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", 'inline; filename="Relatorio-%s-%d.pdf"' % (
                norm(MESES[mes - 1]), ano))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(dados)
        m = re.match(r"/api/foto/(\d+)", self.path)
        if m:
            dados = foto(int(m.group(1)))
            return self._env(dados, tipo_img(dados)) if dados else self._env(b"{}", status=404)
        self._env(b"{}", status=404)

    def do_POST(self):
        if self.path == "/api/login":
            return self._login()
        if self._barrado():
            return
        if self.path == "/api/sair":
            encerrar_sessoes(self._token())
            return self._env(b'{"ok":true}', cabecalhos=[("Set-Cookie", "monitor_sessao=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")])
        if self.path == "/api/backup-agora":
            try:
                nome = fazer_backup("manual")
                return self._env(json.dumps({"ok": True, "nome": nome, "backups": lista_backups()}, ensure_ascii=False).encode())
            except Exception as ex:
                return self._env(json.dumps({"ok": False, "erro": str(ex)}, ensure_ascii=False).encode(), status=500)
        if self.path == "/api/restaurar":
            tam = min(int(self.headers.get("Content-Length") or 0), 10000)
            try:
                restaurar_backup(json.loads(self.rfile.read(tam).decode("utf-8")).get("nome"))
                return self._env(b'{"ok":true}')
            except Exception as ex:
                return self._env(json.dumps({"ok": False, "erro": str(ex)}, ensure_ascii=False).encode(), status=400)
        if self.path == "/api/atualizar":
            threading.Thread(target=ciclo, daemon=True).start()
            return self._env(b'{"ok":true}')
        if self.path == "/api/config":
            tam = min(int(self.headers.get("Content-Length") or 0), 1024 * 1024)
            try:
                erros = salvar_config_da_tela(json.loads(self.rfile.read(tam).decode("utf-8")))
            except Exception as e:
                erros = ["Não foi possível salvar: %s" % e]
            threading.Thread(target=ciclo, daemon=True).start()
            return self._env(json.dumps({"ok": not erros, "erros": erros}, ensure_ascii=False).encode())
        if self.path in ("/api/marcar", "/api/importar", "/api/responsavel", "/api/anotacao", "/api/tarefa", "/api/senha"):
            tam = min(int(self.headers.get("Content-Length") or 0), 2 * 1024 * 1024)
            try:
                corpo = json.loads(self.rfile.read(tam).decode("utf-8-sig"))
                if self.path == "/api/marcar":
                    marcar(corpo)
                    return self._env(b'{"ok":true}')
                if self.path == "/api/responsavel":
                    definir_responsavel(corpo)
                    return self._env(b'{"ok":true}')
                if self.path == "/api/anotacao":
                    anotar(corpo)
                    return self._env(b'{"ok":true}')
                if self.path == "/api/tarefa":
                    tarefa(corpo)
                    return self._env(b'{"ok":true}')
                if self.path == "/api/senha":
                    trocar_senha(corpo)
                    tok = nova_sessao() if corpo.get("nova") else ""
                    return self._env(b'{"ok":true}', cabecalhos=[("Set-Cookie", "monitor_sessao=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (
                        tok, 30 * 86400 if tok else 0))])
                resumo = importar_config(corpo)
                threading.Thread(target=ciclo, daemon=True).start()
                return self._env(json.dumps({"ok": True, "resumo": resumo}, ensure_ascii=False).encode())
            except Exception as e:
                return self._env(json.dumps({"ok": False, "erro": str(e)}, ensure_ascii=False).encode(), status=400)
        if self.path in ("/api/procurar-atualizacao", "/api/instalar-atualizacao"):
            try:
                info = verificar_atualizacao(forcar=True, instalar=self.path.endswith("instalar-atualizacao"))
                return self._env(json.dumps({"ok": True, "atualizacao": info, "versao": VERSAO}, ensure_ascii=False).encode())
            except Exception as ex:
                return self._env(json.dumps({"ok": False, "erro": str(ex)}, ensure_ascii=False).encode(), status=500)
        if self.path == "/api/lidas":
            with TRAVA:
                e = ler_json(ESTADO, {})
                for n in e.get("notificacoes", []):
                    n["lida"] = True
                gravar_json(ESTADO, e)
            return self._env(b'{"ok":true}')
        m = re.match(r"/api/foto/(\d+)", self.path)
        if m:  # o usuário escolheu uma foto (corpo vazio = voltar para a oficial)
            n = int(m.group(1))
            tam = int(self.headers.get("Content-Length") or 0)
            if tam > 6 * 1024 * 1024:
                return self._env(b'{"erro":"foto grande demais"}', status=413)
            dados = self.rfile.read(tam) if tam else b""
            os.makedirs(FOTOS, exist_ok=True)
            destino = os.path.join(FOTOS, "escolhida_%d" % n)
            if not dados:
                if os.path.exists(destino):
                    os.remove(destino)
                return self._env(b'{"ok":true}')
            if not tipo_img(dados):
                return self._env(b'{"erro":"arquivo nao e uma imagem"}', status=400)
            with open(destino, "wb") as f:
                f.write(dados)
            return self._env(b'{"ok":true}')
        self._env(b"{}", status=404)

    def log_message(self, *a):
        pass


def porta_ocupada(porta):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", porta)) == 0


def painel(abrir=True):
    cfg = carregar_config()
    porta = int(cfg.get("porta", 8765))
    url = "http://localhost:%d/" % porta
    if porta_ocupada(porta):  # já está rodando: só abre a tela
        if abrir:
            webbrowser.open(url)
        return
    srv = ThreadingHTTPServer(("127.0.0.1", porta), Painel)
    try:  # o instalador do Mac usa este número para desligar o monitor antes de atualizar
        os.makedirs(DADOS, exist_ok=True)
        with open(os.path.join(DADOS, "monitor.pid"), "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass

    def laco():
        while True:
            ciclo()
            time.sleep(60 * int(carregar_config().get("intervalo_minutos", 30)))
    threading.Thread(target=laco, daemon=True).start()
    threading.Thread(target=laco_atualizacao, daemon=True).start()
    log("Painel no ar em %s (versão %s)" % (url, VERSAO))
    if abrir:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ------------------------------------------------------------------ Configuração
def perguntar(texto, padrao=""):
    r = input("%s%s: " % (texto, " [%s]" % padrao if padrao else "")).strip()
    return r or padrao


def lista(t):
    return [x.strip() for x in re.split(r"[;,]", t) if x.strip()]


def configurar():
    cfg = carregar_config()
    print("\n=== Monitor de Mandatos — configuração ===\n(Enter mantém o valor entre colchetes)")
    for dep in cfg["deputados"]:
        print("\n────────── %s ──────────" % dep["nome"])
        dep["nome"] = perguntar("Nome", dep["nome"])
        print("Procurando na Câmara dos Deputados...")
        try:
            achados = buscar_deputado(dep["nome"])
        except Exception as e:
            achados = []
            print("  ✖ não consegui consultar a Câmara agora (%s). Rode 'configurar' de novo depois." % e)
        if achados:
            esc = achados[0]
            if len(achados) > 1:
                for i, d in enumerate(achados, 1):
                    print("  %d) %s (%s-%s)" % (i, d["nome"], d.get("siglaPartido"), d.get("siglaUf")))
                esc = achados[int(perguntar("Qual?", "1")) - 1]
            dep["id"] = esc["id"]
            print("  ✔ %s (%s-%s) — confira se é a pessoa certa" % (esc["nome"], esc.get("siglaPartido"), esc.get("siglaUf")))
            dep["auto"] = not perguntar("Acompanhar automaticamente todos os projetos de autoria (PL, PLP, PEC, PDL)? (s/n)",
                                        "s" if dep.get("auto", True) else "n").lower().startswith("n")
        dep["temas"] = lista(perguntar("Temas/bandeiras, separados por vírgula", ", ".join(dep.get("temas", []))))
        print("Outros projetos para acompanhar ou apelidos para os de autoria (em branco termina).\n"
              "  Câmara: PL 1234/2023   ·   outra casa (Senado etc.): cole o link da página")
        while True:
            ident = perguntar("Projeto")
            if not ident:
                break
            apelido = perguntar("  Apelido")
            chaves = lista(perguntar("  Palavras-chave para ligar com notícias"))
            if ident.lower().startswith("http"):
                dep["projetos"].append({"tipo": "pagina", "url": ident, "identificacao": apelido or ident,
                                        "apelido": apelido, "palavras_chave": chaves})
                print("  ✔ adicionado")
                continue
            try:
                pid, ok, ementa = resolver_camara(ident)
                ja = next((p for p in dep["projetos"] if p.get("id") == pid), None)
                if ja:
                    ja.update(apelido=apelido or ja.get("apelido", ""), palavras_chave=chaves or ja.get("palavras_chave", []))
                else:
                    dep["projetos"].append({"tipo": "camara", "id": pid, "identificacao": ok, "apelido": apelido,
                                            "palavras_chave": chaves, "ementa": ementa})
                print("  ✔ ok")
            except Exception as e:
                print("  ✖", e)
    gravar_json(CONFIG, cfg)
    print("\n✔ Configuração salva.")


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Monitor de Mandatos " + VERSAO)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("painel")
    p.add_argument("--sem-navegador", action="store_true")
    sub.add_parser("configurar")
    sub.add_parser("verificar")
    a = ap.parse_args()
    if a.cmd == "configurar":
        configurar()
    elif a.cmd == "verificar":
        ciclo()
    else:
        painel(abrir=not getattr(a, "sem_navegador", False))


if __name__ == "__main__":
    main()
