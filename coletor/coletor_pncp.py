#!/usr/bin/env python3
"""Coletor do Radar de Licitações — puxa dados públicos do PNCP.

Usa só a biblioteca padrão do Python 3.9+ (nada para instalar).

Exemplos:
    python coletor_pncp.py                       # Brasil: abertas + encerradas dos últimos 30 dias
    python coletor_pncp.py --ufs SP,MG --dias 60
    python coletor_pncp.py --vencedores 300      # busca vencedores de até 300 licitações encerradas

Saída (pasta ../data):
    licitacoes.json  uma licitação por linha (lido pela página Radar)
    meta.json        data da coleta, totais, parâmetros

Rodando de novo, o arquivo existente é atualizado (mescla por número de controle PNCP)
e encerradas mais antigas que a janela são descartadas.
"""
import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from segmentos import classificar_completo

CONSULTA = "https://pncp.gov.br/api/consulta/v1"
PNCP = "https://pncp.gov.br/api/pncp/v1"
MUNICIPIOS_URL = "https://raw.githubusercontent.com/kelvins/municipios-brasileiros/main/csv/municipios.csv"

MODALIDADES = {
    1: "Leilão eletrônico", 2: "Diálogo competitivo", 3: "Concurso", 4: "Concorrência eletrônica",
    5: "Concorrência presencial", 6: "Pregão eletrônico", 7: "Pregão presencial",
    8: "Dispensa", 9: "Inexigibilidade", 10: "Manifestação de interesse",
    11: "Pré-qualificação", 12: "Credenciamento", 13: "Leilão presencial",
}
# Encerradas: por padrão só as modalidades competitivas (dispensas/inexigibilidades são centenas de milhares por mês)
MOD_ENCERRADAS_PADRAO = [4, 5, 6, 7, 1, 13, 3, 2]
MOD_ABERTAS_PADRAO = [4, 5, 6, 7, 8, 1, 13, 3, 2, 12, 10, 11]

AQUI = os.path.dirname(os.path.abspath(__file__))
PASTA_DADOS = os.path.normpath(os.path.join(AQUI, "..", "data"))


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def get_json(url, params=None, tentativas=5):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    espera = 2
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "radar-licitacoes/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status == 204:
                    return None
                corpo = r.read()
                return json.loads(corpo) if corpo else None
        except urllib.error.HTTPError as e:
            if e.code in (204, 404):
                return None
            if e.code == 400:
                log(f"  400 em {url}: {e.read()[:200]!r}")
                return None
            log(f"  HTTP {e.code}, nova tentativa em {espera}s")
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
            log(f"  erro {e!r}, nova tentativa em {espera}s")
        time.sleep(espera)
        espera = min(espera * 2, 60)
    log(f"  desisti de {url}")
    return None


def paginar(endpoint, params, max_paginas):
    pagina = 1
    while pagina <= max_paginas:
        r = get_json(endpoint, {**params, "pagina": pagina, "tamanhoPagina": 50})
        if not r or not r.get("data"):
            return
        yield from r["data"]
        total = r.get("totalPaginas") or 1
        if pagina == 1 and total > 1:
            log(f"    {r.get('totalRegistros')} registros em {total} páginas")
        if pagina >= total:
            return
        pagina += 1
        time.sleep(0.15)


def carregar_municipios():
    cache = os.path.join(AQUI, "municipios.csv")
    if not os.path.exists(cache):
        log("Baixando coordenadas dos municípios (uma vez só)...")
        with urllib.request.urlopen(MUNICIPIOS_URL, timeout=60) as r, open(cache, "wb") as f:
            f.write(r.read())
    coords = {}
    with open(cache, encoding="utf-8") as f:
        for linha in csv.DictReader(f):
            coords[linha["codigo_ibge"]] = (round(float(linha["latitude"]), 4), round(float(linha["longitude"]), 4))
    return coords


def resumir(c, coords):
    uo = c.get("unidadeOrgao") or {}
    oe = c.get("orgaoEntidade") or {}
    ibge = str(uo.get("codigoIbge") or "")
    lat, lon = coords.get(ibge, (None, None))
    objeto = " ".join((c.get("objetoCompra") or "").split())
    cnpj = oe.get("cnpj") or ""
    ano, seq = c.get("anoCompra"), c.get("sequencialCompra")
    _seg, _sub, _nat = classificar_completo(objeto + " " + (c.get("informacaoComplementar") or "")[:300])
    return {
        "id": c.get("numeroControlePNCP"),
        "obj": objeto[:400],
        "seg": _seg, "sub": _sub, "nat": _nat,
        "mod": c.get("modalidadeNome") or MODALIDADES.get(c.get("modalidadeId"), ""),
        "disp": c.get("modoDisputaNome"),
        "sit": c.get("situacaoCompraNome"),
        "srp": bool(c.get("srp")),
        "uf": uo.get("ufSigla"),
        "mun": uo.get("municipioNome"),
        "ibge": ibge,
        "lat": lat,
        "lon": lon,
        "org": oe.get("razaoSocial"),
        "cnpj": cnpj,
        "uni": uo.get("nomeUnidade"),
        "vest": c.get("valorTotalEstimado"),
        "vhom": c.get("valorTotalHomologado"),
        "pub": (c.get("dataPublicacaoPncp") or "")[:10],
        "ab": c.get("dataAberturaProposta"),
        "enc": c.get("dataEncerramentoProposta"),
        "link": f"https://pncp.gov.br/app/editais/{cnpj}/{ano}/{seq}" if cnpj and ano and seq else c.get("linkSistemaOrigem"),
        "orig": c.get("linkSistemaOrigem"),
        "ano": ano,
        "seq": seq,
        "atl": (c.get("dataAtualizacao") or c.get("dataInclusao") or "")[:19],
    }


def buscar_vencedores(reg):
    """Vencedores por item (resultado homologado). Perdedores não estão na API: ficam nas atas."""
    ano, seq = reg.get("ano"), reg.get("seq")
    if not (ano and seq):
        return None
    base = f"{PNCP}/orgaos/{reg['cnpj']}/compras/{ano}/{seq}/itens"
    itens = get_json(base, {"pagina": 1, "tamanhoPagina": 100}) or []
    fornecedores = {}
    for it in itens:
        if not it.get("temResultado"):
            continue
        for res in get_json(f"{base}/{it['numeroItem']}/resultados") or []:
            chave = res.get("niFornecedor") or res.get("nomeRazaoSocialFornecedor")
            f = fornecedores.setdefault(chave, {"cnpj": res.get("niFornecedor"), "nome": res.get("nomeRazaoSocialFornecedor"), "valor": 0.0, "itens": 0})
            f["valor"] += float(res.get("valorTotalHomologado") or 0)
            f["itens"] += 1
        time.sleep(0.1)
    return sorted(fornecedores.values(), key=lambda f: -f["valor"])[:8]


PORTAIS = [
    ("cnetmobile.estaleiro.serpro.gov.br", "Compras.gov.br"), ("comprasgovernamentais.gov.br", "Compras.gov.br"), ("compras.gov.br", "Compras.gov.br"),
    ("portaldecompraspublicas.com.br", "Portal de Compras Públicas"), ("bllcompras.com", "BLL Compras"), ("bnccompras.com", "BNC Compras"),
    ("licitanet.com.br", "Licitanet"), ("licitardigital.com.br", "Licitar Digital"), ("ammlicita.org.br", "AMM Licita"),
    ("licitacoes-e2.bb.com.br", "Licitações-e (BB)"), ("licitacoes-e.com.br", "Licitações-e (BB)"), ("compras.mg.gov.br", "Compras MG"),
    ("comprasbr.com.br", "ComprasBR"), ("pregaobanrisul.com.br", "Pregão Banrisul"), ("licitamaisbrasil.com.br", "Licita Mais Brasil"),
    ("compras.rs.gov.br", "Compras RS"), ("siades.es.gov.br", "SIGA ES"), ("compras.rj.gov.br", "Compras RJ"), ("bec.sp.gov.br", "BEC-SP"),
    ("e-compras.am.gov.br", "e-Compras AM"), ("comprasnet.ba.gov.br", "Comprasnet BA"), ("compras.pe.gov.br", "PE Integrado"),
    ("licitacon.com.br", "Licitacon"), ("bbmnetlicitacoes.com.br", "BBMNET"), ("bbmnet.com.br", "BBMNET"), ("novobbmnet.com.br", "BBMNET"),
    ("comprasparana.pr.gov.br", "Compras Paraná"), ("portaldecompras.sc.gov.br", "Compras SC"), ("e-lic.sc.gov.br", "e-LIC SC"),
]


def portal_de(url):
    """Nome do portal onde acontece a disputa, a partir do link de origem informado ao PNCP."""
    if not url:
        return ""
    host = re.sub(r"^https?://", "", str(url).strip().lower()).split("/")[0].split(":")[0]
    host = host[4:] if host.startswith("www.") else host
    if not host or "." not in host:
        return ""
    for dom, nome in PORTAIS:
        if host == dom or host.endswith("." + dom):
            return nome
    return host


def gerar_pagina(lista, meta, pasta, limite=12_000_000):
    """Versão enxuta para a página: sem campos que ela não usa, dividida em partes de até ~12 MB."""
    import shutil
    shutil.rmtree(pasta, ignore_errors=True)
    os.makedirs(pasta)
    fora = {"orig", "atl"}
    agora_iso = dt.datetime.now().isoformat()
    partes, atual, tam = [], [], 0
    for r in lista:
        # reclassifica sempre: mudanças nas regras de segmento valem também para o histórico
        r["seg"], r["sub"], r["nat"] = classificar_completo(r.get("obj") or "")
        o = {k: v for k, v in r.items() if k not in fora and v not in (None, "", False, [])}
        pt = portal_de(r.get("orig"))
        if pt:
            o["portal"] = pt
            if (r.get("enc") or "") >= agora_iso and r.get("orig", "").startswith("http"):
                o["orig"] = r["orig"][:240]  # link direto da sala de disputa, só para as abertas
        o["obj"] = (o.get("obj") or "")[:300]
        if str(o.get("link", "")).startswith("https://pncp.gov.br/app/editais/"):
            o.pop("link")  # a página remonta esse link
        linha = json.dumps(o, ensure_ascii=False, separators=(",", ":"))
        if atual and tam + len(linha) > limite:
            partes.append(atual); atual, tam = [], 0
        atual.append(linha); tam += len(linha.encode("utf-8")) + 2
    if atual:
        partes.append(atual)
    nomes = []
    for i, p in enumerate(partes, 1):
        nome = f"lic_{i}.json"
        with open(os.path.join(pasta, nome), "w", encoding="utf-8") as f:
            f.write("[\n" + ",\n".join(p) + "\n]\n")
        nomes.append(nome)
    json.dump({**meta, "partes": nomes}, open(os.path.join(pasta, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log(f"Página: {len(nomes)} parte(s) em {pasta}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ufs", help="lista de UFs separadas por vírgula (padrão: Brasil inteiro)")
    ap.add_argument("--dias", type=int, default=30, help="janela de encerradas, em dias (padrão 30)")
    ap.add_argument("--sem-abertas", action="store_true")
    ap.add_argument("--sem-encerradas", action="store_true")
    ap.add_argument("--incluir-dispensas-encerradas", action="store_true", help="também coleta dispensas/inexigibilidades encerradas (muito volume)")
    ap.add_argument("--vencedores", type=int, default=0, help="busca vencedores de até N licitações encerradas com valor homologado")
    ap.add_argument("--max-paginas", type=int, default=2000, help="limite de páginas por consulta (50 registros cada)")
    ap.add_argument("--saida", default=PASTA_DADOS)
    ap.add_argument("--modo", choices=["auto", "leve", "completo"], default="auto",
                    help="leve: só o que foi publicado ou alterado desde a última coleta; completo: varre todas as abertas; "
                         "auto: completo aos domingos, sem coleta anterior ou com a última completa há mais de 8 dias")
    a = ap.parse_args()

    os.makedirs(a.saida, exist_ok=True)
    arq = os.path.join(a.saida, "licitacoes.json")
    ufs = [u.strip().upper() for u in a.ufs.split(",")] if a.ufs else [None]
    hoje = dt.date.today()
    coords = carregar_municipios()

    registros = {}
    if os.path.exists(arq):
        try:
            for r in json.load(open(arq, encoding="utf-8")):
                if r.get("id"):
                    registros[r["id"]] = r
            log(f"{len(registros)} licitações já no arquivo; vou atualizar.")
        except (json.JSONDecodeError, OSError):
            log("Arquivo anterior ilegível; começando do zero.")

    meta_ant = {}
    try:
        meta_ant = json.load(open(os.path.join(a.saida, "meta.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    ult_completa = (meta_ant.get("ultima_completa") or "")[:10]
    modo = a.modo
    if modo == "auto":
        velha = not ult_completa or (hoje - dt.date.fromisoformat(ult_completa)).days > 8
        modo = "completo" if (not registros or hoje.weekday() == 6 or velha) else "leve"
    log(f"Modo de coleta: {modo} (última completa: {ult_completa or 'nunca'})")
    pendentes = set(meta_ant.get("pendentes") or [])   # dias de atualização que falharam antes e precisam ser refeitos

    def guardar(c):
        r = resumir(c, coords)
        if r["id"]:
            antigo = registros.get(r["id"])
            if antigo and antigo.get("venc"):
                r["venc"] = antigo["venc"]
            registros[r["id"]] = r

    if not a.sem_abertas and modo == "completo":
        limite = (hoje + dt.timedelta(days=365)).strftime("%Y%m%d")
        for uf in ufs:
            for m in MOD_ABERTAS_PADRAO:
                log(f"Abertas · {uf or 'Brasil'} · {MODALIDADES[m]}")
                p = {"dataFinal": limite, "codigoModalidadeContratacao": m}
                if uf:
                    p["uf"] = uf
                for c in paginar(f"{CONSULTA}/contratacoes/proposta", p, a.max_paginas):
                    guardar(c)

    if not a.sem_encerradas:
        mods = MOD_ENCERRADAS_PADRAO + ([8, 9] if a.incluir_dispensas_encerradas else [])
        # em blocos de 7 dias para não estourar a paginação.
        # Se já houve coleta, busca só as publicações desde a última (menos 2 dias de folga).
        inicio = hoje - dt.timedelta(days=a.dias)
        try:
            ult = json.load(open(os.path.join(a.saida, "meta.json"), encoding="utf-8")).get("gerado_em", "")[:10]
            if ult and registros:
                inicio = max(inicio, dt.date.fromisoformat(ult) - dt.timedelta(days=2))
                log(f"Encerradas: buscando só a partir de {inicio:%d/%m} (coleta anterior em {ult}).")
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        while inicio <= hoje:
            fim = min(inicio + dt.timedelta(days=6), hoje)
            for uf in ufs:
                for m in mods:
                    log(f"Publicadas {inicio:%d/%m}–{fim:%d/%m} · {uf or 'Brasil'} · {MODALIDADES[m]}")
                    p = {"dataInicial": inicio.strftime("%Y%m%d"), "dataFinal": fim.strftime("%Y%m%d"), "codigoModalidadeContratacao": m}
                    if uf:
                        p["uf"] = uf
                    for c in paginar(f"{CONSULTA}/contratacoes/publicacao", p, a.max_paginas):
                        guardar(c)
            inicio = fim + dt.timedelta(days=1)

    # Atualizações: tudo o que mudou no PNCP desde a última coleta (nova publicação, mudança de situação, sessão
    # adiada, retificação, homologação). Pega também licitações antigas que mudaram. Se a coleta ficou parada
    # alguns dias, recupera todos os dias que faltaram (até a janela de --dias). Dias que falharam ficam pendentes.
    ult_atl = (meta_ant.get("atualizado_ate") or meta_ant.get("gerado_em") or "")[:10]
    falhas = set()
    if registros and ult_atl:
        d0 = max(dt.date.fromisoformat(ult_atl) - dt.timedelta(days=1), hoje - dt.timedelta(days=a.dias))
        dias_atl = sorted({d0 + dt.timedelta(days=i) for i in range((hoje - d0).days + 1)} | {dt.date.fromisoformat(x) for x in pendentes if x >= (hoje - dt.timedelta(days=a.dias)).isoformat()})
        mods_enc = set(MOD_ENCERRADAS_PADRAO + ([8, 9] if a.incluir_dispensas_encerradas else []))
        agora_iso = dt.datetime.now().isoformat()
        n_novas = n_alt = 0
        for d in dias_atl:
            for m in MOD_ABERTAS_PADRAO:
                p = {"dataInicial": d.strftime("%Y%m%d"), "dataFinal": d.strftime("%Y%m%d"), "codigoModalidadeContratacao": m}
                log(f"Alteradas em {d:%d/%m} · {MODALIDADES[m]}")
                pag, ok = 1, True
                while True:
                    r = get_json(f"{CONSULTA}/contratacoes/atualizacao", {**p, "pagina": pag, "tamanhoPagina": 50})
                    if r is None and pag == 1:
                        # 204 = nada no dia; erro de verdade cai aqui também, então confere uma segunda vez
                        r2 = get_json(f"{CONSULTA}/contratacoes/atualizacao", {**p, "pagina": 1, "tamanhoPagina": 50})
                        if r2 is None:
                            break
                        r = r2
                    if r is None:
                        ok = False; break
                    for c in r.get("data") or []:
                        cid = c.get("numeroControlePNCP")
                        aberta = (c.get("dataEncerramentoProposta") or "") >= agora_iso
                        if cid in registros or aberta or m in mods_enc:
                            n_alt += cid in registros; n_novas += cid not in registros
                            guardar(c)
                    if pag >= (r.get("totalPaginas") or 1):
                        break
                    pag += 1
                    time.sleep(0.15)
                if not ok:
                    falhas.add(d.isoformat())
        log(f"Atualizações: {n_alt} licitações alteradas e {n_novas} novas; dias com falha: {sorted(falhas) or 'nenhum'}")

    # descarta encerradas fora da janela
    corte = (hoje - dt.timedelta(days=a.dias)).isoformat()
    agora = dt.datetime.now().isoformat()
    for k in [k for k, r in registros.items() if (r.get("enc") or "9999") < agora and (r.get("pub") or "") < corte]:
        del registros[k]

    if a.vencedores:
        alvo = [r for r in registros.values() if (r.get("vhom") or 0) > 0 and "venc" not in r and r.get("cnpj")]
        alvo.sort(key=lambda r: -(r.get("vhom") or 0))
        for i, r in enumerate(alvo[: a.vencedores], 1):
            log(f"Vencedores {i}/{min(len(alvo), a.vencedores)} · {r['mun']}/{r['uf']} · {r['obj'][:60]}")
            r["venc"] = buscar_vencedores(r)

    lista = sorted(registros.values(), key=lambda r: r.get("enc") or r.get("pub") or "", reverse=True)
    tmp = arq + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in lista) + "\n]\n")
    os.replace(tmp, arq)
    meta = {"gerado_em": agora[:19], "total": len(lista), "fonte": "PNCP — pncp.gov.br", "exemplo": False,
            "parametros": {"ufs": a.ufs or "Brasil", "dias_encerradas": a.dias}, "modo": modo,
            "ultima_completa": agora[:19] if modo == "completo" else ult_completa,
            "atualizado_ate": hoje.isoformat(), "pendentes": sorted(falhas)}
    json.dump(meta, open(os.path.join(a.saida, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    gerar_pagina(lista, meta, os.path.join(a.saida, "pagina"))
    log(f"Pronto: {len(lista)} licitações em {arq}")


if __name__ == "__main__":
    main()
