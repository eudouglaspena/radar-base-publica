#!/usr/bin/env python3
"""Base de derrotados para a página do Radar: junta os casos (inabilitações e desclassificações lidas das atas,
julgamentos e recursos do PNCP) de todos os meses da base histórica, limpa o nome da empresa, completa o CNPJ quando
dá, refaz a categoria do motivo com regras mais finas e liga cada motivo ao serviço da assessoria que resolve.

Entrada: pasta da base (um diretório por mês com casos.jsonl e participantes.jsonl).
Saída (pasta --saida):
  AAAA-S.json    casos do semestre (S = 1 ou 2): lista de linhas (ver "colunas" no índice)
  empresas.json  uma linha por empresa: derrotas, motivos mais comuns, UFs, segmentos, última derrota
  indice.json    colunas, contagens por ano, categorias, serviços e hash de cada arquivo
Uso: python derrotados.py --base /tmp/base --saida /tmp/derrotados
"""
import argparse, collections, glob, hashlib, json, os, re, datetime as dt

CNPJ_RE = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")
LIXO_NOME = re.compile(r"^(total do|vencedor|licitante \d|participante \d|empresa \d|fornecedor \d|item \d|lote \d|r\$|true|false|infelizmente|conforme|ata de|o pregoeiro|a pregoeira)", re.I)
PREFIXOS = [
    r"^.*?\bfornecedor\s+(?=[^\s])",               # "27 Desclassificação/inabilitação de empresa Fornecedor X" / "53 NOME Fornecedor X"
    r"^\d+\s+sistema\s+o fornecedor\s+",
    r"^(agente de contrata[cç][aã]o|pregoeir[oa]|comiss[aã]o|presidente)\s+",
    r"^\d+\s+",
    r"^(a |o )?(empresa|licitante|arrematante|proponente)\s*:?\s+",
]
SUFIXOS = [r"\s+foi\b.*$", r"\s*[-–,;:]\s*$", r"\s+(cnpj|inscrita|inscrito)\b.*$"]


def limpar_nome(nome):
    n = " ".join((nome or "").split())
    cnpj = None
    m = CNPJ_RE.search(n)
    if m:
        cnpj = re.sub(r"\D", "", m.group())
        n = (n[:m.start()] + " " + n[m.end():]).strip(" -–")
    for p in PREFIXOS:
        n2 = re.sub(p, "", n, flags=re.I)
        if n2 and len(n2) >= 3:
            n = n2
    for s in SUFIXOS:
        n = re.sub(s, "", n, flags=re.I)
    n = re.sub(r"^[\d.\-/ ]+(?=[A-Za-zÀ-ú])", "", n).strip(" .-–,;:")
    if len(n) < 4 or LIXO_NOME.match(n) or re.fullmatch(r"[\d.,R$ ]+", n) or len(n.split()) > 18:
        n = ""
    return n.upper(), cnpj


def chave_nome(n):
    n = re.sub(r"[^A-Z0-9 ]", " ", n.upper().translate(str.maketrans("ÁÀÂÃÉÊÍÓÔÕÚÇ", "AAAAEEIOOOUC")))
    n = re.sub(r"\b(LTDA|ME|EPP|EIRELI|S A|SA|S/A|MEI|COMERCIO|COMERCIAL|E|DE|DA|DO|DOS|DAS)\b", " ", n)
    return " ".join(n.split())


LIXO_MOTIVO = [r"In[ií]cio do tempo de inten[cç][aã]o de recursos?.*$", r"Agendada a retomada da sess[aã]o.*$", r"Eventos do (Lote|Item) Evento.*$", r"\s*\.\.\s*(AGENTE DE CONTRATA[CÇ][AÃ]O|PREGOEIR[OA])\s*$"]


def limpar_motivo(m):
    m = " ".join((m or "").split())
    for p in LIXO_MOTIVO:
        m = re.sub(p, "", m, flags=re.I)
    return m.strip(" .;-")[:600]


CATEGORIAS = [
    ("Desistência do próprio licitante", r"a pedido d[oa] (licitante|empresa|fornecedor)|solicit(ou|a[cç][aã]o d[ao]) (a |sua )?(desclassifica|cancelamento)|desist|solicitou.*por e-?mail|se confundi|erro (no|ao) (cadastr|lan[cç])"),
    ("Fora da margem de 10% (IN 73/2022)", r"10\s?%|in\s*73|art\.? ?22"),
    ("Garantia (seguro-garantia, caução, fiança)", r"ap[oó]lice|seguro[- ]garantia|cau[cç][aã]o|fian[cç]a banc|garantia (de|da) proposta"),
    ("Preço inexequível", r"inexequ|exequibilidade|muito abaixo"),
    ("Preço acima do estimado / não negociou", r"acima d[oa]s? (valor|pre[cç]o|m[eé]dia|refer|estimad|or[cç]ad|m[aá]ximo|aceit|edital)|(valor|pre[cç]o) (de refer|estimad|m[aá]ximo|or[cç]ad)|superior ao (valor|pre[cç]o|estimad|or[cç]ad)|n[aã]o (aceitou|respondeu a|houve|chegou|alcan[cç]ou|atingiu|reduziu|conseguiu)\b.{0,40}(negocia|valor|pre[cç]o|oferta)|negocia[cç][aã]o (infrut|sem [eê]xito|frustrada)|aus[eê]ncia de negocia|impossibilidade de negocia"),
    ("Documento vencido", r"vencid|validade (expirada|vencida)|fora do prazo de validade"),
    ("Atestado de capacidade técnica", r"atestado|capacidade t[eé]cnica|acervo|\bcat\b|experi[eê]ncia anterior|qualifica[cç][aã]o t[eé]cnica"),
    ("Qualificação econômico-financeira", r"balan[cç]o|[ií]ndices? (cont|de liq|financ)|liquidez|patrim[oô]nio l[ií]quido|capital (social|m[ií]nimo)|fal[eê]ncia|recupera[cç][aã]o judicial"),
    ("Regularidade fiscal e trabalhista", r"regularidade fiscal|\bcnd\b|certid[aã]o negativa|fgts|\bcrf\b|trabalhist|cndt|fazenda|d[eé]bitos|tribut|inscri[cç][aã]o (estadual|municipal)|contribuintes"),
    ("Habilitação jurídica", r"contrato social|ato constitutivo|estatuto|procura[cç][aã]o|representante legal|\bccmei\b"),
    ("Registro, alvará ou licença técnica", r"\bcrea\b|\bcau\b|conselho|alvar[aá]|licen[cç]a (sanit|ambient|de funcion)|anvisa|registro (no|na|junto)|autoriza[cç][aã]o de funcionamento"),
    ("Produto fora da especificação (catálogo, amostra, marca)", r"cat[aá]logo|amostra|ficha t[eé]cnica|especifica[cç]|marca|modelo|laudo|prospecto|folder|n[aã]o atende (a|ao|o|as|aos)? ?(descri|termo|solicitad|exig|requisit|caracter)|desacordo|reprovad|caracter[ií]stic|descritivo|parecer t[eé]cnico|an[aá]lise t[eé]cnica|inferior"),
    ("Proposta ou planilha irregular", r"planilha|proposta (ajustada|readequada|final|atualizada|de pre[cç]o)|composi[cç][aã]o de custos|bdi|encargos|proposta (em )?desacordo"),
    ("Declarações", r"declara[cç]"),
    ("Não enviou no prazo / não respondeu", r"prazo|n[aã]o (enviou|anexou|encaminhou|respondeu|se manifestou|compareceu|conseguimos contato)|deixou de (enviar|anexar|encaminhar)|ausente|abandon|inerte|convoca[cç][aã]o"),
    ("SICAF / cadastro", r"sicaf|cadastro|crc"),
    ("Deixou de apresentar documentos (geral)", r"deixou de apresentar|n[aã]o apresent|aus[eê]ncia d[eo]s? documento|documenta[cç][aã]o (incompleta|exigida|solicitada)|documentos de habilita"),
    ("Decisão em recurso", r"recurso"),
    ("Descumpriu item do edital", r"item [\d.]+ do edital|regras edital|descumpri|n[aã]o atendeu (ao|o|aos)? ?(item|edital|exig)|exig[eê]ncias? do edital"),
]
CAT_RE = [(n, re.compile(p, re.I)) for n, p in CATEGORIAS]

SERVICO = {
    "Desistência do próprio licitante": "Gestão operacional de pregões (proposta certa na primeira vez)",
    "Fora da margem de 10% (IN 73/2022)": "Estratégia de lances e precificação",
    "Garantia (seguro-garantia, caução, fiança)": "Gestão de garantias contratuais",
    "Preço inexequível": "Planilha de custos e defesa de exequibilidade",
    "Preço acima do estimado / não negociou": "Pesquisa de preços praticados e estratégia de lances",
    "Documento vencido": "Gestão de documentos e certidões (controle de validade)",
    "Atestado de capacidade técnica": "Assessoria de habilitação técnica",
    "Qualificação econômico-financeira": "Assessoria de habilitação econômico-financeira",
    "Regularidade fiscal e trabalhista": "Gestão de documentos e certidões (controle de validade)",
    "Habilitação jurídica": "Assessoria de habilitação jurídica",
    "Registro, alvará ou licença técnica": "Assessoria de habilitação técnica",
    "Produto fora da especificação (catálogo, amostra, marca)": "Análise técnica de edital e de proposta",
    "Proposta ou planilha irregular": "Elaboração de proposta e planilha",
    "Declarações": "Análise preventiva de edital (checklist de habilitação)",
    "Não enviou no prazo / não respondeu": "Acompanhamento de pregões e controle de prazos",
    "SICAF / cadastro": "Cadastro e manutenção no SICAF e portais",
    "Deixou de apresentar documentos (geral)": "Análise preventiva de edital (checklist de habilitação)",
    "Decisão em recurso": "Recursos e contrarrazões (jurídico)",
    "Descumpriu item do edital": "Análise preventiva de edital (checklist de habilitação)",
    "Outros": "Diagnóstico da participação",
}


def categoria(m):
    for n, r in CAT_RE:
        if r.search(m):
            return n
    return "Outros"


COLUNAS = ["enc", "uf", "mun", "org", "obj", "seg", "sub", "mod", "vest", "empresa", "cnpj", "tipo", "categoria", "motivo", "lic", "fonte", "ata"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--saida", required=True)
    a = ap.parse_args()
    os.makedirs(a.saida, exist_ok=True)
    # nome -> cnpj, a partir dos participantes de cada licitação e dos próprios casos com CNPJ
    por_lic = collections.defaultdict(dict)
    nome_cnpj = collections.defaultdict(collections.Counter)
    for f in glob.glob(os.path.join(a.base, "*", "participantes.jsonl")):
        for l in open(f, encoding="utf-8", errors="replace"):
            try: p = json.loads(l)
            except json.JSONDecodeError: continue
            c = re.sub(r"\D", "", p.get("cnpj") or "")
            nm, _ = limpar_nome(p.get("nome") or "")
            if len(c) == 14 and nm:
                por_lic[p.get("lic")][chave_nome(nm)] = c
                nome_cnpj[chave_nome(nm)][c] += 1
    casos, vistos = [], set()
    for f in sorted(glob.glob(os.path.join(a.base, "*", "casos.jsonl"))):
        for l in open(f, encoding="utf-8", errors="replace"):
            try: r = json.loads(l)
            except json.JSONDecodeError: continue
            nome, cn = limpar_nome(r.get("empresa"))
            cnpj = re.sub(r"\D", "", r.get("cnpj") or "") or cn
            if cnpj and len(cnpj) != 14:
                cnpj = None
            k = chave_nome(nome) if nome else ""
            if not cnpj and k:
                cnpj = por_lic.get(r.get("lic"), {}).get(k)
                if not cnpj and nome_cnpj.get(k):
                    c, n = nome_cnpj[k].most_common(1)[0]
                    if n >= 2 or len(nome_cnpj[k]) == 1:
                        cnpj = c
            if not nome and not cnpj:
                continue
            motivo = limpar_motivo(r.get("motivo"))
            if len(motivo) < 8:
                continue
            chave = (r.get("lic"), cnpj or k, motivo[:80])
            if chave in vistos:
                continue
            vistos.add(chave)
            cat = r.get("categoria") if r.get("categoria") not in (None, "Outros") else categoria(motivo)
            if cat == "Outros":
                cat = categoria(motivo)
            casos.append({"enc": r.get("enc") or "", "uf": r.get("uf"), "mun": r.get("mun"), "org": (r.get("org") or "")[:90], "obj": " ".join((r.get("obj") or "").split())[:200],
                          "seg": r.get("seg"), "sub": r.get("sub"), "mod": r.get("mod"), "vest": r.get("vest"), "empresa": nome[:120], "cnpj": cnpj,
                          "tipo": r.get("tipo"), "categoria": cat, "motivo": motivo, "lic": r.get("lic"), "fonte": r.get("fonte"), "ata": r.get("ata")})
    hoje = dt.date.today().isoformat()
    por_ano = collections.defaultdict(list)
    for c in casos:
        if not ("2021-01-01" <= (c["enc"] or "") <= hoje):   # data de encerramento errada na fonte: usa o ano da licitação
            m = re.search(r"/(\d{4})$", c["lic"] or "")
            c["enc"] = (m.group(1) + "-01-01") if m and "2021" <= m.group(1) <= hoje[:4] else ""
        if not c["enc"]:
            continue
        sem = "1" if c["enc"][5:7] <= "06" else "2"
        por_ano[c["enc"][:4] + "-" + sem].append([c[k] for k in COLUNAS])
    arquivos = {}
    for ano, linhas in sorted(por_ano.items()):
        linhas.sort(key=lambda x: x[0], reverse=True)
        txt = json.dumps(linhas, ensure_ascii=False, separators=(",", ":"))
        open(os.path.join(a.saida, f"{ano}.json"), "w", encoding="utf-8").write(txt)
        arquivos[ano] = {"n": len(linhas), "h": hashlib.sha1(txt.encode()).hexdigest()[:10]}
    # empresas
    emp = {}
    for c in casos:
        k = c["cnpj"] or "n:" + chave_nome(c["empresa"])
        e = emp.setdefault(k, {"nome": collections.Counter(), "cnpj": c["cnpj"], "n": 0, "inab": 0, "cat": collections.Counter(), "ufs": collections.Counter(), "segs": collections.Counter(), "ult": "", "vest": 0.0})
        if c["empresa"]: e["nome"][c["empresa"]] += 1
        e["n"] += 1; e["inab"] += c["tipo"] == "inabilitação"; e["cat"][c["categoria"]] += 1
        if c["uf"]: e["ufs"][c["uf"]] += 1
        if c["seg"]: e["segs"][c["seg"]] += 1
        e["ult"] = max(e["ult"], c["enc"] or ""); e["vest"] += float(c["vest"] or 0)
    linhas = []
    for k, e in emp.items():
        nome = e["nome"].most_common(1)[0][0] if e["nome"] else ""
        linhas.append([k, nome, e["cnpj"], e["n"], e["inab"], [x for x, _ in e["cat"].most_common(3)], [x for x, _ in e["ufs"].most_common(3)],
                       [x for x, _ in e["segs"].most_common(2)], e["ult"], round(e["vest"])])
    linhas.sort(key=lambda x: (-x[3], x[1]))
    txt = json.dumps(linhas, ensure_ascii=False, separators=(",", ":"))
    open(os.path.join(a.saida, "empresas.json"), "w", encoding="utf-8").write(txt)
    cats = collections.Counter(c["categoria"] for c in casos)
    idx = {"gerado_em": dt.datetime.now().isoformat(timespec="seconds"), "colunas": COLUNAS,
           "empresas_colunas": ["chave", "nome", "cnpj", "derrotas", "inabilitacoes", "motivos", "ufs", "segmentos", "ultima", "valor_estimado_em_jogo"],
           "casos": len(casos), "com_cnpj": sum(1 for c in casos if c["cnpj"]), "empresas": len(linhas), "anos": arquivos,
           "empresas_h": hashlib.sha1(txt.encode()).hexdigest()[:10],
           "categorias": cats.most_common(), "servicos": SERVICO,
           "segmentos": [s for s, _ in collections.Counter(c["seg"] for c in casos if c["seg"]).most_common()]}
    json.dump(idx, open(os.path.join(a.saida, "indice.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print(json.dumps({k: idx[k] for k in ("casos", "com_cnpj", "empresas")}, ensure_ascii=False), {a: v["n"] for a, v in arquivos.items()})


if __name__ == "__main__":
    main()
