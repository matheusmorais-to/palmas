"""Robô diário: baixa os dados da Câmara, confere e só então troca os arquivos do site.

python robo.py                    coleta, confere e monta
python robo.py --aceitar-mudanca  aceita diferença grande em relação à última versão boa
                                  (coleta incompleta continua barrada)

Saída 0: pode publicar. Saída 1: barrado, a pasta site/ não foi tocada.
"""
import json, re, shutil, subprocess, sys, tempfile, time, datetime, collections, os
from pathlib import Path
import montar, salarios, licitacoes, tribunais, emendas

AQUI = Path(__file__).resolve().parent
SITE = AQUI / "site"
API = "https://palmas.nexlegis.com.br/api/"
HOJE = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).date()   # hora de Palmas
ANOS = tuple(range(2025, HOJE.year + 1))

class Barrado(Exception): pass

def exige(ok, motivo):
    if not ok: raise Barrado(motivo)

# ---------- 1. coleta ----------
def baixar(caminho):
    """Uma resposta da Câmara. Tenta 4 vezes; se a Câmara recusar, desiste em vez de insistir."""
    erro = ""
    for n in range(4):
        if n: time.sleep(20 * n)
        r = subprocess.run(["curl", "-s", "-m", "90", "-w", "\n%{http_code}", API + caminho], capture_output=True)
        corpo, _, cod = r.stdout.rpartition(b"\n")
        cod = cod.decode(errors="replace")
        if cod in ("401", "403"): raise Barrado(f"a Câmara recusou o acesso (código {cod}) em {caminho}")
        if cod == "200":
            try: return json.loads(corpo)
            except ValueError: erro = "a resposta não veio como dado"
        else: erro = f"código {cod}"
    raise Barrado(f"a Câmara não respondeu direito: {erro} em {caminho}")

def lista(caminho, por_pagina, pausa=.6):
    """Baixa todas as páginas e confere se a soma bate com o total que a Câmara informa."""
    erro = ""
    for _ in range(2):      # se um registro novo entrar no meio da coleta, recomeça uma vez
        itens, p, total = [], 1, None
        while True:
            d = baixar(f"{caminho}{'&' if '?' in caminho else '?'}per_page={por_pagina}&page={p}")
            exige(isinstance(d, dict) and isinstance(d.get("data"), list) and isinstance(d.get("total"), int) and isinstance(d.get("last_page"), int), f"formato diferente do esperado em {caminho}")
            if total is None: total = d["total"]
            if d["total"] != total or d.get("current_page") != p: erro = "o total mudou durante a coleta"; break
            itens += d["data"]
            if p >= max(d["last_page"], 1): erro = ""; break
            p += 1; time.sleep(pausa)
        if erro: continue
        if len(itens) != total: erro = f"vieram {len(itens)} de {total} registros"
        elif len({x["id"] for x in itens}) != len(itens): erro = "vieram registros repetidos"
        else: return itens
    raise Barrado(f"coleta incompleta em {caminho}: {erro}")

def coletar():
    mats = []
    for a in ANOS:
        l = lista(f"materias?ano={a}", 100); print(f"{a}: {len(l)} propostas"); mats += l
    vers = lista("vereadores/lista?show_all=true", 15)
    vot = lista("sessoes/votacoes", 15)
    try: sal = salarios.coletar(HOJE)
    except salarios.Ruim as e: raise Barrado(str(e))
    print(f"salários até {sal['ate']}: R$ {sal['total']:,.2f}")
    print(f"{len(vers)} vereadores na lista da Câmara; {len(vot)} votações")
    try:
        t = (SITE / "dados" / "licitacoes.js").read_text(encoding="utf-8"); anterior = json.loads(t[t.index("=") + 1:].rstrip().rstrip(";"))
    except (OSError, ValueError): anterior = None
    try: lic = licitacoes.coletar(HOJE, anterior)
    except licitacoes.Ruim as e: lic = None; avisar(f"⚠️ Licitações não atualizadas hoje (fica a última versão boa): {e}")
    try: trib = tribunais.coletar(HOJE)
    except tribunais.Ruim as e: trib = None; avisar(f"⚠️ Decisões dos Tribunais de Contas não atualizadas hoje (fica a última versão boa): {e}")
    try: em = emendas.coletar(HOJE)
    except Exception as e: em = None; avisar(f"⚠️ Emendas dos vereadores não atualizadas hoje (fica a última versão boa): {e}")
    return dict(quando=HOJE.strftime("%d/%m/%Y"), mats=mats, vers=vers, votacoes=len(vot), salario=sal, lic=lic, trib=trib, em=em)

# ---------- 2. a coleta está inteira? ----------
def conferir_coleta(b):
    s = b["salario"]; exige(s["total"] > 12e6 and 10000 < s["mensal"] < 60000 and 23 <= s["pessoas"] < 80, "o total de salários veio estranho")
    ids = set()
    for m in b["mats"]:
        falta = [k for k in ("id", "slug", "numero", "nome_materia", "situacao", "ementa", "ano", "tipo", "vereadores", "midias", "data_publicacao") if k not in m]
        exige(not falta, f"proposta {m.get('id')} veio sem {', '.join(falta)}")
        exige(m["ano"] in ANOS, f"proposta {m['id']} veio com ano {m['ano']}")
        exige(m["tipo"] and m["tipo"].get("id") and m["slug"] and m["nome_materia"], f"proposta {m['id']} veio sem tipo ou nome")
        ids.add(m["id"])
    exige(len(ids) == len(b["mats"]), "há propostas repetidas")
    n = len(b["mats"])
    vazias = sum(not (m["ementa"] or "").strip() for m in b["mats"]); exige(vazias <= n * .02, f"{vazias} propostas sem texto")
    soltas = sum(not any(q.get("vereador") for q in m["vereadores"]) for m in b["mats"]); exige(soltas <= n * .04, f"{soltas} propostas sem vereador")
    exige(23 <= len(b["vers"]) <= 45, f"a lista de vereadores veio com {len(b['vers'])} nomes")
    for v in b["vers"]: exige(v.get("id") and v.get("nome_exibicao") and v.get("nome"), "vereador sem nome na lista")
    sem = sum(not (v.get("funcao_gestao") or []) for v in b["vers"]); exige(sem <= 3, f"{sem} vereadores vieram sem o cargo")

# ---------- 3. mudou demais? / o site saiu certo? ----------
def ler(pasta):
    """Lê um site pronto: resumo, propostas de cada vereador e pedidos da busca."""
    def js(f):
        t = f.read_text(encoding="utf-8"); return json.loads(t[t.index("=") + 1:].rstrip().rstrip(";"))
    r = js(pasta / "dados" / "resumo.js")
    return r, {v["id"]: js(pasta / "dados" / f"{v['slug']}.js") for v in r["vereadores"]}, js(pasta / "dados" / "busca.js")

def conferir_site(pasta, b):
    r, p, busca = ler(pasta)
    exige((pasta / "index.html").stat().st_size > 15000, "a página principal está faltando")
    exige(len({v["slug"] for v in r["vereadores"]}) == len(r["vereadores"]), "dois vereadores com o mesmo endereço")
    real = collections.Counter(q["vereador_id"] for m in b["mats"] for q in m["vereadores"])
    for v in r["vereadores"]:
        n = len(p[v["id"]])
        exige(n == sum(sum(t[1:]) for t in v["tipos"]) == sum(v["grupos"]) == real[v["id"]], f"os números de {v['nome']} não fecham")
        for x in ("pres", "extra"): exige(x not in v, "a presença voltou para o site")
    t = (pasta / "dados" / "recentes.js").read_text(encoding="utf-8"); rec = json.loads(t[t.index("=") + 1:].rstrip().rstrip(";"))
    ds = [x[4] for x in rec["lista"]]
    exige(len(ds) >= 50 and ds == sorted(ds, reverse=True) and ds[0] <= HOJE.isoformat(), "as propostas recentes estão fora de ordem")
    exige(all(x[7] and max(x[7]) < len(r["vereadores"]) for x in rec["lista"]), "uma proposta recente sem autor")
    exige(len(busca["ped"]) > 0 and len(busca["tipos"]) > 0, "a busca ficou vazia")
    tam = len(busca["ped"])
    exige(all(len(x[4]) >= 2 and max(x[4]) < tam for x in busca["rep"]), "a lista de pedidos repetidos está errada")
    exige(all(0 <= k < len(r["vereadores"]) for x in busca["ped"] for k in x[3]), "um pedido aponta para um vereador que não existe")
    t = (pasta / "dados" / "mapa.js").read_text(encoding="utf-8"); mp = json.loads(t[t.index("=") + 1:].rstrip().rstrip(";"))
    exige(len(mp["lugares"]) >= 50 and sum(1 for x in mp["lugares"] if x[1] is not None) >= 30, "o mapa ficou sem lugares")
    exige(all(-10.8 < x[1] < -9.9 and -48.6 < x[2] < -47.8 for x in mp["lugares"] if x[1] is not None), "um lugar do mapa caiu fora de Palmas")
    exige(all(0 <= int(a) < len(r["vereadores"]) and all(i < len(mp["lugares"]) for i, _ in l) for a, l in mp["por"].items()), "o mapa aponta para vereador ou lugar que não existe")
    exige(all(len(v.get("temas", [])) == 4 and sum(v["temas"]) <= sum(v["grupos"]) for v in r["vereadores"]) and sum(sum(v["temas"]) for v in r["vereadores"]) >= 1000, "a contagem por assunto (saúde, educação...) veio estranha")
    lc = pasta / "dados" / "licitacoes.js"; exige(lc.exists(), "as licitações sumiram do site")
    t = lc.read_text(encoding="utf-8"); motivo = licitacoes.conferir(json.loads(t[t.index("=") + 1:].rstrip().rstrip(";")), HOJE); exige(not motivo, f"licitações: {motivo}")
    tb = pasta / "dados" / "tribunais.js"; exige(tb.exists(), "as decisões dos Tribunais de Contas sumiram do site")
    t = tb.read_text(encoding="utf-8"); motivo = tribunais.conferir(json.loads(t[t.index("=") + 1:].rstrip().rstrip(";")), HOJE); exige(not motivo, f"tribunais: {motivo}")
    em = pasta / "dados" / "emendas.js"; exige(em.exists(), "as emendas dos vereadores sumiram do site")
    t = em.read_text(encoding="utf-8"); motivo = emendas.conferir(json.loads(t[t.index("=") + 1:].rstrip().rstrip(";")), HOJE); exige(not motivo, f"emendas: {motivo}")
    for f in (pasta / "dados").glob("*.js"): exige("email_publico" not in f.read_text(encoding="utf-8"), "dado que não devia sair no site")
    return r, p, busca

def comparar(antes, agora):
    """Compara com a última versão boa. Devolve tudo o que parece estranho."""
    (r0, p0, b0), (r1, p1, b1), e = antes, agora, []
    def props(p): return {x[0]: x for l in p.values() for x in l}
    a, n = props(p0), props(p1)
    sumiu, novo = len(a.keys() - n.keys()), len(n.keys() - a.keys())
    if sumiu > max(15, len(a) * .005): e.append(f"sumiram {sumiu} propostas que estavam no site")
    if novo > max(400, len(a) * .1): e.append(f"entraram {novo} propostas de uma vez")
    for v in r0["vereadores"]:
        i = v["id"]
        if i not in p1: e.append(f"{v['nome']} sumiu do site"); continue
        x, y = len(p0[i]), len(p1[i])
        if x - y > max(5, x * .05): e.append(f"{v['nome']} caiu de {x} para {y} propostas")
    o0, o1 = ({v["id"] for v in r["vereadores"] if v.get("oficial")} for r in (r0, r1))
    if len(o0 ^ o1) > 5: e.append(f"a lista de vereadores mudou em {len(o0 ^ o1)} nomes")
    ig = a.keys() & n.keys()
    tx = sum(a[i][6] != n[i][6] for i in ig)
    if tx > max(50, len(ig) * .02): e.append(f"{tx} propostas mudaram de texto")
    for k, nome in ((5, "pedidos na busca"), (4, "repetidos")):
        x, y = (len(z["ped" if k == 5 else "rep"]) for z in (b0, b1))
        if abs(x - y) > max(400 if k == 5 else 60, x * .1): e.append(f"{nome}: de {x} para {y}")
    e += salarios.estranho(r0.get("salario"), r1["salario"])
    print(f"comparação: {novo} propostas novas, {sumiu} removidas, {sum(a[i][4] != n[i][4] for i in ig)} mudaram de situação")
    return e

# ---------- 4. tudo junto ----------
def rodar(b, aceitar=False, gravar=True):
    """Monta em pasta separada. Só troca os arquivos do site depois que tudo passou."""
    conferir_coleta(b)
    antes = ler(SITE)
    b["antigos"] = antes[0]["vereadores"]
    with tempfile.TemporaryDirectory() as tmp:
        novo = Path(tmp) / "site"
        shutil.copytree(SITE, novo); shutil.rmtree(novo / "dados")
        montar.SITE, montar.CACHE, montar.ANOS = novo, Path(tmp) / "cache", ANOS
        montar.montar(b)
        motivo = licitacoes.conferir(b["lic"], HOJE) if b.get("lic") else "não vieram"
        if not motivo: montar.gravar("licitacoes.js", "var LIC", montar.J(b["lic"]))
        else:
            if b.get("lic"): avisar(f"⚠️ Licitações não atualizadas hoje (fica a última versão boa): {motivo}")
            if (SITE / "dados" / "licitacoes.js").exists(): shutil.copy(SITE / "dados" / "licitacoes.js", novo / "dados" / "licitacoes.js")
        motivo = tribunais.conferir(b["trib"], HOJE) if b.get("trib") else "não vieram"
        if not motivo: montar.gravar("tribunais.js", "var TRIB", montar.J(b["trib"]))
        else:
            if b.get("trib"): avisar(f"⚠️ Decisões dos Tribunais de Contas não atualizadas hoje (fica a última versão boa): {motivo}")
            if (SITE / "dados" / "tribunais.js").exists(): shutil.copy(SITE / "dados" / "tribunais.js", novo / "dados" / "tribunais.js")
        motivo = "não vieram"
        if b.get("em"):
            t = (novo / "dados" / "resumo.js").read_text(encoding="utf-8")
            atuais = [v["nome"] for v in json.loads(t[t.index("=") + 1:].rstrip().rstrip(";"))["vereadores"]]
            b["em"] = emendas.do_mandato(b["em"], atuais); motivo = emendas.conferir(b["em"], HOJE)
        if not motivo: montar.gravar("emendas.js", "var EM", montar.J(b["em"]))
        else:
            if b.get("em"): avisar(f"⚠️ Emendas dos vereadores não atualizadas hoje (fica a última versão boa): {motivo}")
            if (SITE / "dados" / "emendas.js").exists(): shutil.copy(SITE / "dados" / "emendas.js", novo / "dados" / "emendas.js")
        agora = conferir_site(novo, b)
        estranho = comparar(antes, agora)
        if estranho and aceitar: print("aceito por uma pessoa: " + "; ".join(estranho))
        exige(aceitar or not estranho, "; ".join(estranho))
        if gravar: shutil.copytree(novo, SITE, dirs_exist_ok=True)

def avisar(texto):
    print(texto)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f: f.write(texto + "\n")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        rodar(coletar(), "--aceitar-mudanca" in sys.argv)
        avisar("✅ Coleta completa e conferida. O site pode ser publicado.")
    except Exception as e:      # qualquer erro barra: na dúvida, não publica
        avisar(f"⛔ NÃO PUBLICADO. O site continua com a última versão boa. Motivo: {e if isinstance(e, Barrado) else type(e).__name__ + ': ' + str(e)}")
        sys.exit(1)
