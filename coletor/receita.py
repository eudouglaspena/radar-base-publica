#!/usr/bin/env python3
"""Dados cadastrais da Receita Federal (CNPJ, dados abertos) para as empresas da base de derrotados.

Lê os arquivos mensais da Receita (Empresas, Estabelecimentos, Sócios, Simples e as tabelas de códigos), já baixados
numa pasta, e guarda só as empresas pedidas: razão social, nome fantasia, situação cadastral, abertura, porte,
Simples/MEI, capital social, natureza jurídica, atividade principal, endereço, telefones, e-mail e sócios
(nome e qualificação; o CPF parcial e a faixa etária dos sócios não são guardados).

Uso: python receita.py --zips /tmp/rf --cnpjs lista.txt --saida receita.json [--mes 2026-12]
"""
import argparse, csv, datetime as dt, io, json, os, re, zipfile

SIT = {"01": "Nula", "02": "Ativa", "03": "Suspensa", "04": "Inapta", "08": "Baixada"}
PORTE = {"00": "Não informado", "01": "ME", "03": "EPP", "05": "Demais"}


def linhas(zips, prefixo):
    for nome in sorted(os.listdir(zips)):
        if not nome.startswith(prefixo) or not nome.endswith(".zip"):
            continue
        with zipfile.ZipFile(os.path.join(zips, nome)) as z:
            for interno in z.namelist():
                with z.open(interno) as f:
                    for raw in f:
                        yield raw


def campos(raw):
    return next(csv.reader([raw.decode("latin-1")], delimiter=";", quotechar='"'))


def tabela(zips, prefixo):
    out = {}
    for raw in linhas(zips, prefixo):
        c = campos(raw)
        if len(c) >= 2:
            out[c[0]] = c[1]
    return out


def tel(ddd, n):
    n = re.sub(r"\D", "", n or ""); ddd = re.sub(r"\D", "", ddd or "")
    return f"({ddd}) {n[:-4]}-{n[-4:]}" if len(n) >= 8 else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", required=True); ap.add_argument("--cnpjs", required=True); ap.add_argument("--saida", required=True)
    ap.add_argument("--mes", default="")
    a = ap.parse_args()
    alvo = {re.sub(r"\D", "", l) for l in open(a.cnpjs) if len(re.sub(r"\D", "", l)) == 14}
    bases = {c[:8].encode() for c in alvo}
    print("CNPJs pedidos", len(alvo), flush=True)
    mun = tabela(a.zips, "Municipios"); cnae = tabela(a.zips, "Cnaes"); nat = tabela(a.zips, "Naturezas"); qual = tabela(a.zips, "Qualificacoes")
    emp = {}
    for raw in linhas(a.zips, "Empresas"):
        if raw[1:9] in bases:
            c = campos(raw)
            emp[c[0]] = {"razao": c[1], "natureza": nat.get(c[2], c[2]), "capital": float((c[4] or "0").replace(".", "").replace(",", ".") or 0), "porte": PORTE.get(c[5], c[5])}
    print("empresas", len(emp), flush=True)
    simp = {}
    for raw in linhas(a.zips, "Simples"):
        if raw[1:9] in bases:
            c = campos(raw)
            simp[c[0]] = {"simples": c[1] == "S", "mei": c[4] == "S"}
    socios = {}
    for raw in linhas(a.zips, "Socios"):
        if raw[1:9] in bases:
            c = campos(raw)
            socios.setdefault(c[0], []).append([c[2].strip(), qual.get(c[4], c[4]), c[5][:4] if c[5] else ""])
    print("sócios de", len(socios), "empresas", flush=True)
    out = {}
    for raw in linhas(a.zips, "Estabelecimentos"):
        if raw[1:9] not in bases:
            continue
        c = campos(raw)
        cnpj = c[0] + c[1] + c[2]
        if cnpj not in alvo:
            continue
        b = c[0]; e = emp.get(b, {}); s = simp.get(b, {})
        end = " ".join(x for x in [c[13], c[14]] if x).strip()
        end = end + (", " + c[15] if c[15] else "") + (" - " + c[16] if c[16] else "")
        out[cnpj] = {"razao": e.get("razao", ""), "fantasia": c[4], "matriz": c[3] == "1", "situacao": SIT.get(c[5], c[5]),
                     "desde": f"{c[6][:4]}-{c[6][4:6]}-{c[6][6:]}" if len(c[6]) == 8 else "",
                     "abertura": f"{c[10][:4]}-{c[10][4:6]}-{c[10][6:]}" if len(c[10]) == 8 else "",
                     "porte": "MEI" if s.get("mei") else e.get("porte", ""), "simples": bool(s.get("simples")), "capital": e.get("capital"),
                     "natureza": e.get("natureza", ""), "cnae": c[11], "atividade": cnae.get(c[11], ""),
                     "endereco": end.strip(), "bairro": c[17], "cep": c[18], "uf": c[19], "municipio": mun.get(c[20], c[20]),
                     "telefones": [t for t in (tel(c[21], c[22]), tel(c[23], c[24])) if t], "email": (c[27] or "").strip().lower(),
                     "socios": [[n, q] for n, q, _ in sorted(socios.get(b, []), key=lambda x: x[2])[:6]]}
    print("estabelecimentos encontrados", len(out), "de", len(alvo), flush=True)
    res = {"mes_receita": a.mes, "gerado_em": dt.datetime.now().isoformat(timespec="seconds"), "colunas": None, "empresas": out}
    json.dump(res, open(a.saida, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("com e-mail", sum(1 for v in out.values() if v["email"]), "com telefone", sum(1 for v in out.values() if v["telefones"]),
          "ativas", sum(1 for v in out.values() if v["situacao"] == "Ativa"), "MB", round(os.path.getsize(a.saida) / 1e6, 1), flush=True)


if __name__ == "__main__":
    main()
