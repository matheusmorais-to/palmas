"""Salários pagos aos vereadores, somados da folha de pagamento da Câmara.

O portal da transparência tem acesso automático para o público e pede um cabeçalho próprio:
https://acessoainformacao.palmas.to.leg.br (Serviços > Acesso Automatizado aos Dados Abertos).
Só o total sai daqui. Nenhum dado pessoal é guardado.
"""
import collections, json, subprocess, time, urllib.parse

API = "https://acessoainformacao.palmas.to.leg.br/api/sgservidores?"
VAGAS = 23
# 13º adiantado dentro da folha comum (não aparece como linha separada). Chave: matrícula e ano.
ADIANTADO_NA_FOLHA = {("413072610", 2025): 1043239, ("413072610", 2026): 1043200}

class Ruim(Exception): pass

def mes_da_folha(ano, mes):
    q = urllib.parse.urlencode(dict(acao="listar", ano=ano, mes=mes, txtbusca="VEREADOR", limit="0, 1000"))
    for n in range(4):
        if n: time.sleep(20 * n)
        r = subprocess.run(["curl", "-s", "-m", "90", "-w", "\n%{http_code}", "-H", "X-NucleoGov-Services: true", API + q], capture_output=True)
        corpo, _, cod = r.stdout.rpartition(b"\n"); cod = cod.decode(errors="replace")
        if cod in ("401", "403"): raise Ruim(f"o portal da transparência recusou o acesso (código {cod})")
        try: d = json.loads(corpo) if cod == "200" else None
        except ValueError: d = None
        if not isinstance(d, dict) or not isinstance(d.get("total"), int): continue
        l = d.get("dados") or []
        if len(l) == d["total"]: return [x for x in l if x["cargo"].upper().startswith("VEREADOR")]
    raise Ruim(f"a folha de pagamento de {mes}/{ano} não veio completa")

def coletar(hoje):
    """Soma todos os meses já fechados, de janeiro de 2025 até o mês passado."""
    linhas, ate, a, m = [], None, 2025, 1
    while (a, m) < (hoje.year, hoje.month):
        l = mes_da_folha(a, m)
        if not any(x["tipo"] == "Folha Normal" for x in l):
            if (hoje.year - a) * 12 + hoje.month - m > 3: raise Ruim(f"a folha de {m}/{a} está vazia")
            break       # o mês passado ainda não foi publicado: o contador segue pela estimativa
        linhas += l; ate = f"{a}-{m:02d}"
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
        time.sleep(.5)
    return somar(linhas, ate)

def somar(linhas, ate):
    cent = lambda v: round(float(v) * 100)
    if len({x["chave"] for x in linhas}) != len(linhas): raise Ruim("a folha veio com pagamentos repetidos")
    por_mes = collections.Counter((x["ano"], x["mes"]) for x in linhas if x["tipo"] == "Folha Normal")
    for k, n in por_mes.items():
        if not 20 <= n <= 32: raise Ruim(f"a folha de {k[1]}/{k[0]} tem {n} vereadores")
    total = sum(cent(x["proventos"]) for x in linhas)
    # o 13º de dezembro já inclui o adiantamento, então o adiantamento sai da soma
    com13 = {(x["matricula"], int(x["ano"])) for x in linhas if x["tipo"] == "13º Salário"}
    total -= sum(cent(x["proventos"]) for x in linhas if x["tipo"].startswith("Adiantamento") and (x["matricula"], int(x["ano"])) in com13)
    total -= sum(v for k, v in ADIANTADO_NA_FOLHA.items() if k in com13)
    ult = [cent(x["salario_base"]) for x in linhas if x["tipo"] == "Folha Normal" and f"{x['ano']}-{int(x['mes']):02d}" == ate]
    mensal = collections.Counter(ult).most_common(1)[0][0]
    return dict(total=total / 100, ate=ate, mensal=mensal / 100, vagas=VAGAS, pessoas=len({x["nome"] for x in linhas}))

def estranho(antes, agora):
    """Compara com a última versão boa."""
    e = []
    if not antes: return e
    folha = antes["mensal"] * VAGAS
    n = lambda s: int(s[:4]) * 12 + int(s[5:])
    d = n(agora["ate"]) - n(antes["ate"]); dif = agora["total"] - antes["total"]
    if d < 0: e.append("a folha de pagamento perdeu meses")
    elif d == 0 and abs(dif) > folha * .25: e.append(f"o total de salários mudou R$ {dif:,.2f} sem mês novo")
    elif d > 0 and not folha * .5 * d <= dif <= folha * (d + 2.5): e.append(f"o total de salários subiu R$ {dif:,.2f} em {d} mês(es)")
    if abs(agora["mensal"] / antes["mensal"] - 1) > .15: e.append(f"o salário mudou de R$ {antes['mensal']:,.2f} para R$ {agora['mensal']:,.2f}")
    return e
