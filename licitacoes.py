"""Licitações e compras da Prefeitura de Palmas, do Portal Nacional de Contratações Públicas (PNCP).

A lei 14.133/2021 obriga a Prefeitura a publicar ali todas as contratações.
Consulta pública, sem senha: https://pncp.gov.br/api/consulta/swagger-ui/index.html
Só entram as compras do CNPJ da Prefeitura (Município de Palmas). Câmara e Estado ficam de fora.
"""
import json, re, subprocess, time

API = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"
CNPJ = "24851511000185"
MODALIDADES = range(1, 14)       # leilão, concurso, concorrência, pregão, dispensa, inexigibilidade, credenciamento...
GRUPO = (("Pregão", "pregao"), ("Concorrência", "concorrencia"), ("Dispensa", "dispensa"), ("Inexigibilidade", "inexigibilidade"))

class Ruim(Exception): pass

def pagina(a, b, mod, p):
    q = f"{API}?dataInicial={a}&dataFinal={b}&codigoModalidadeContratacao={mod}&cnpj={CNPJ}&pagina={p}&tamanhoPagina=50"
    for n in range(6):
        if n: time.sleep(20 * n)       # o portal limita pedidos seguidos: espera e tenta de novo
        r = subprocess.run(["curl", "-s", "-m", "90", "-w", "\n%{http_code}", q], capture_output=True)
        corpo, _, cod = r.stdout.rpartition(b"\n"); cod = cod.decode(errors="replace")
        if cod == "204": return dict(data=[], totalRegistros=0, totalPaginas=0)
        try: d = json.loads(corpo) if cod == "200" else None
        except ValueError: d = None
        if isinstance(d, dict) and isinstance(d.get("data"), list) and isinstance(d.get("totalRegistros"), int): return d
    raise Ruim(f"o PNCP não respondeu (modalidade {mod}, {a}, página {p})")

def grupo(nome):
    return next((g for k, g in GRUPO if nome.startswith(k)), "outra")

def titulo(s):
    s = re.sub(r"^\d+\s*[-–]\s*", "", (s or "").strip())
    return s.title() if s.isupper() else s

def coletar(hoje):
    brutos = []
    for ano in range(2025, hoje.year + 1):
        a, b = f"{ano}0101", (hoje.strftime("%Y%m%d") if ano == hoje.year else f"{ano}1231")
        for mod in MODALIDADES:
            p, l = 1, []
            while True:
                d = pagina(a, b, mod, p); l += d["data"]; time.sleep(1)
                if p >= d["totalPaginas"]: break
                p += 1
            if len(l) != d["totalRegistros"]: raise Ruim(f"vieram {len(l)} de {d['totalRegistros']} compras (modalidade {mod}, {ano})")
            brutos += l
    vistos, itens = set(), []
    for x in brutos:
        k = x["numeroControlePNCP"]
        if k in vistos or x["orgaoEntidade"]["cnpj"] != CNPJ: continue
        vistos.add(k)
        objeto = re.sub(r"^\s*\[[^\]]*\]\s*-?\s*", "", x.get("objetoCompra") or "").strip()
        itens.append([objeto[:420], titulo(x["unidadeOrgao"]["nomeUnidade"]), grupo(x["modalidadeNome"]), x["modalidadeNome"],
                      round(x.get("valorTotalEstimado") or 0, 2), x["dataPublicacaoPncp"][:10], (x.get("dataEncerramentoProposta") or "")[:16],
                      x["situacaoCompraNome"], f'{x["numeroCompra"]}/{x["anoCompra"]}', f'{CNPJ}/{x["anoCompra"]}/{x["sequencialCompra"]}'])
    itens.sort(key=lambda r: (r[5], r[9]), reverse=True)
    print(f"licitações: {len(itens)} compras da Prefeitura no PNCP")
    return dict(quando=hoje.strftime("%d/%m/%Y"), itens=itens)

def conferir(lic, hoje):
    """Devolve o motivo se algo estiver estranho; None se está tudo certo."""
    it = lic.get("itens") if isinstance(lic, dict) else None
    if not it or len(it) < 500: return f"vieram poucas licitações ({len(it or [])})"
    if any(len(r) != 10 or not r[0] or not r[9].startswith(CNPJ) for r in it): return "uma licitação veio sem texto ou de outro órgão"
    ds = [r[5] for r in it]
    if ds != sorted(ds, reverse=True) or ds[0] > hoje.isoformat(): return "as licitações estão fora de ordem"
    if len({r[9] for r in it}) != len(it): return "há licitações repetidas"
    return None
