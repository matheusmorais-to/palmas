"""Emendas parlamentares dos vereadores de Palmas, do Portal da Transparência da Prefeitura.

Duas consultas públicas, sem senha (o mesmo sistema da página "Emendas Municipais"):
- emendas_parlamentares?acao=buscaAvancada&esfera=3 : cada emenda municipal, com autor, área,
  valor previsto, valor realizado, objeto e situação;
- sgdespesas?acao=listar&exec_orc=true : os empenhos, liquidações e pagamentos feitos com dinheiro
  de emendas, com quem recebeu (página "Execução Orçamentária e Financeira de Emendas Parlamentares").
Só entram os pagamentos de emendas MUNICIPAIS (dos vereadores). Emendas de deputados e senadores ficam de fora.
Quem recebeu como pessoa física não aparece pelo nome nem pelo CPF: entra só na soma.
"""
import json, re, subprocess, time, unicodedata

API = "https://acessoainformacao.palmas.to.gov.br/api/"
EMENDAS = API + "emendas_parlamentares?acao=buscaAvancada&esfera=3&limit=0,5000"
DESPESAS = API + "sgdespesas?acao=listar&exec_orc=true&limit=0,50000"
PAGINA = "https://acessoainformacao.palmas.to.gov.br/cidadao/informacao/emendas_municipais"
PAGINA_DESP = "https://acessoainformacao.palmas.to.gov.br/cidadao/outras_informacoes/sg_execucao_orcamentaria"
DESDE = 2025
SITUACAO = {"1": "Não liberada", "2": "Em execução", "3": "Concluída", "4": "Não iniciada", "5": "Cancelada",
            "6": "Aguardando prestação de contas", "7": "Prestação de contas rejeitada", "8": "Impedida", "9": "Ajuste técnico"}

class Ruim(Exception): pass

def norm(s):
    return " ".join(unicodedata.normalize("NFKD", (s or "").upper()).encode("ascii", "ignore").decode().replace(".", " ").split())

# nome usado no site -> como aparece nos textos da Prefeitura (já sem acento e em maiúsculas)
VER = [("Júnior Brasão", r"JUNIOR BRASAO"), ("Major Negreiros", r"MAJOR NEGREIROS"), ("Marilon Barbosa", r"MARILON BAR?OSA|MARILON"),
       ("Mauro Lacerda", r"MAURO LACERDA"), ("Eudes Assis", r"EUDES ASSIS|EUDES"), ("Marcio Reis", r"MARCIO (DA COSTA )?REIS"),
       ("Solange Duailibe", r"SOLANGE DUAILIBE|SOLANGE"), ("Josmundo Vila Nova", r"JOSMUNDO"), ("Waldson da Agesp", r"WALDSON"),
       ("Professora Iolanda Castro", r"IOLANDA"), ("Rubens Uchôa", r"RUBENS UCHOA|RUBENS"),
       ("Daniel Nascimento", r"DANIEL NASCIMENTO|VEREADORA? DANIEL\b"), ("Folha", r"FOLHA"), ("Joatan de Jesus", r"JOATA[NM]"),
       ("Pedro Cardoso", r"PEDRO CARDOSO"), ("Jucelino Rodrigues", r"JUCELINO"), ("Rogério Freitas", r"ROGERIO FREITAS"),
       ("Laudecy Coimbra", r"LAUDECY"), ("Dr. Vinicius Pires", r"VINICIUS PIRES"), ("Débora Guedes", r"DEBORA GUEDES"),
       ("Carlos Amastha", r"AMASTHA"), ("Marycats da Causa Animal", r"MARYCATS"), ("Marcos Junior", r"MARCOS JUNIOR"),
       ("Zé Branquim", r"ZE BRANQUIM|BRANQUIM"), ("Balaio", r"BALAIO|ALAIR GOMES"), ("Thamires do Coletivo Somos", r"THAMIRES"),
       ("Karina Café", r"KARINA CAFE"), ("Juarez Rigol", r"JUAREZ RIGOL"), ("Dian Carlos", r"DIAN CARLOS"),
       ("Filipe Martins", r"FILIPE MARTINS"), ("Alex Mascarenhas", r"ALEX MASCARENHAS"), ("Delma Freitas", r"DELMA FREITAS"),
       ("Moisemar Marinho", r"MOISEMAR"), ("Thiago Borges", r"THIAGO BORGES"), ("Léo da Saúde", r"LEO DA SAUDE"),
       ("Miguel Barros", r"MIGUEL BARROS"), ("Nonatão da 4", r"NONATAO"), ("Pastor Manoel Bomfin", r"MANOEL BOMFI[MN]"),
       ("Walter Viana", r"WALTER VIANA"), ("Nego", r"^NEGO$|VEREADORA? NEGO\b")]
VRX = [(n, re.compile(r"(?<![A-Z])(?:" + p + r")(?![A-Z])")) for n, p in VER]

def autores(txt):
    t = norm(txt)
    return [n for n, rx in VRX if rx.search(t)]

def autores_desc(desc):
    """Vereador citado no texto de uma despesa: só logo depois de VEREADOR/EMENDA, para não pegar nome de rua."""
    t, out = norm(desc), []
    for m in re.finditer(r"(?:VEREADORA?|VER|PARLAMENTAR|EMENDA|AUTORIA D[OA])\b.{0,60}", t):
        out += [n for n, rx in VRX if rx.search(m.group(0)) and n not in out]
    return out

def pedir(url, onde):
    for n in range(5):
        if n: time.sleep(20 * n)
        r = subprocess.run(["curl", "-s", "-m", "300", "-w", "\n%{http_code}", "-H", "X-NucleoGov-Services: true", url], capture_output=True)
        corpo, _, cod = r.stdout.rpartition(b"\n")
        try: d = json.loads(corpo) if cod == b"200" else None
        except ValueError: d = None
        if isinstance(d, dict) and isinstance(d.get("dados"), list): return d
    raise Ruim(f"o portal da Prefeitura não respondeu ({onde})")

CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
def limpa(s):
    s = " ".join((s or "").replace("\u00a0", " ").split())
    s = CPF.sub("", s)
    while True:
        t = re.sub(r"^(VALOR EMPENHADO REFERENTE A:?|REGULARIZA[ÇC][ÃA]O[^:]{0,80}:)\s*", "", s, flags=re.I)
        if t == s: break
        s = t
    return s.strip()

def frase(s):
    """MAIÚSCULAS -> só a primeira letra maiúscula, para ler melhor."""
    s = limpa(s)
    s = re.sub(r",?\s*PROVENIENTE\s+DA\s+EMENDA.*$", "", s, flags=re.I)
    s = re.sub(r",?\s*NO VALOR DE R\$.*$", "", s, flags=re.I).strip(" .,;–-")
    if s.isupper() or sum(c.isupper() for c in s) > 0.6 * sum(c.isalpha() for c in s): s = s[:1] + s[1:].lower()
    return s[:1].upper() + s[1:]

def curto(s, n=170):
    s = frase(s)
    s = re.sub(r"\bPROCESSO ELETR[ÔO]NICO\b\s*", "", s, flags=re.I)
    s = re.sub(r"\b(PROCESSO|NUP|NIP|NUP E-PALMAS)[\s:Nº°]*[\d./-]+\s*[-|:]?\s*", "", s, flags=re.I).strip(" -|:")
    s = s[:1].upper() + s[1:]
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"

def valor(s):
    s = (s or "0").strip()
    return float(s.replace(".", "").replace(",", ".")) if "," in s else float(s)

def nome_emp(s):
    s = " ".join(re.sub(r"\b\d{11}\b|\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", "", s or "").split()).strip(" -")   # MEI traz o CPF no nome
    return s.title().replace(" Ltda", " Ltda").replace(" De ", " de ").replace(" Da ", " da ").replace(" Do ", " do ").replace(" Dos ", " dos ").replace(" Das ", " das ").replace(" E ", " e ").replace(" Em ", " em ").replace(" A ", " a ").replace(" Contra ", " contra ") if s.isupper() else s

def coletar(hoje):
    E = pedir(EMENDAS, "emendas")["dados"]
    D = pedir(DESPESAS, "pagamentos das emendas")["dados"]
    emendas, cod = [], {}
    for x in E:
        ano = int(x.get("ano") or 0)
        if ano < DESDE or x.get("desativado") not in ("0", 0, None): continue
        a = autores(x.get("autoria"))
        if not a: a = [" ".join((x.get("autoria") or "Sem autor").title().split())]
        num = (x.get("numero") or "").strip()
        cod[norm(num).replace(" ", "")] = a
        emendas.append([ano, num, a, x.get("funcao_governo") or "Sem área informada", frase(x.get("objeto")),
                        round(valor(x.get("valor_previsto")), 2), round(valor(x.get("valor_realizado")), 2),
                        SITUACAO.get(str(x.get("status_execucao")), "Sem situação")])
    emendas.sort(key=lambda e: (-e[0], -e[5]))
    emp, pf = {}, [0, 0.0]
    for x in D:
        if x.get("movimento") != "Pagamento": continue
        fonte = x.get("fonte_nome") or ""
        if not (re.search(r"VEREADOR", fonte, re.I) or re.match(r"Recursos n", fonte)): continue   # só emendas municipais
        d = x.get("data") or ""
        if not re.fullmatch(r"\d\d/\d\d/\d{4}", d) or int(d[-4:]) < DESDE: continue
        v = valor(x.get("pagamento") or x.get("valor"))
        if v <= 0: continue
        a = autores(fonte) if re.search("VEREADOR", fonte, re.I) else []
        if not a:
            for m in re.finditer(r"(20\d{6}[A-Z]?)", norm(x.get("descricao")).replace(" ", "")):
                a = cod.get("EPI" + m.group(1)) or cod.get(m.group(1)) or []
                if a: break
        if not a: a = autores_desc(x.get("descricao"))
        doc = re.sub(r"\D", "", x.get("cpf_cnpj") or "")
        if len(doc) <= 11:             # pessoa física: só soma, sem nome e sem CPF
            pf[0] += 1; pf[1] += v; continue
        doc = doc.zfill(14)
        e = emp.setdefault(doc, [doc, nome_emp(x.get("fornecedor")), 0.0, 0, {}, []])
        e[2] += v; e[3] += 1
        for n in (a or ["Vereador não informado"]): e[4][n] = e[4].get(n, 0) + v / max(1, len(a))
        e[5].append([d[6:] + "-" + d[3:5] + "-" + d[:2], round(v, 2), a, curto(x.get("descricao"))])
    lista = []
    for e in emp.values():
        e[2] = round(e[2], 2)
        e[4] = sorted([[n, round(v, 2)] for n, v in e[4].items()], key=lambda p: -p[1])
        e[5] = sorted(e[5], key=lambda p: p[0], reverse=True)
        lista.append(e)
    lista.sort(key=lambda e: -e[2])
    return dict(quando=hoje.strftime("%d/%m/%Y"), emendas=emendas, empresas=lista, pf=[pf[0], round(pf[1], 2)],
                fonte=PAGINA, fonte_desp=PAGINA_DESP)

def do_mandato(d, nomes):
    """Só os vereadores do mandato atual (nomes como aparecem no site). As emendas de 2025 foram
    escolhidas em 2024, pela Câmara anterior: as de quem não está mais no mandato saem."""
    nomes = set(nomes)
    E = [e for e in d["emendas"] if any(a in nomes for a in e[2])]
    for e in E: e[2] = [a for a in e[2] if a in nomes]
    P = []
    for p in d["empresas"]:
        it = []
        for x in p[5]:
            if x[2] and not any(a in nomes for a in x[2]): continue
            it.append([x[0], x[1], [a for a in x[2] if a in nomes], x[3]])
        if not it: continue
        v = {}
        for x in it:
            for a in (x[2] or ["Vereador não informado"]): v[a] = v.get(a, 0) + x[1] / max(1, len(x[2]))
        P.append([p[0], p[1], round(sum(x[1] for x in it), 2), len(it), sorted([[a, round(y, 2)] for a, y in v.items()], key=lambda q: -q[1]), it])
    P.sort(key=lambda p: -p[2])
    return dict(d, emendas=E, empresas=P)

def conferir(d, hoje):
    """None se está bom; senão, o motivo para não publicar."""
    try:
        E, P = d["emendas"], d["empresas"]
        if len(E) < 100: return f"poucas emendas ({len(E)})"
        if len(P) < 20: return f"poucas entidades pagas ({len(P)})"
        for e in E:
            if len(e) != 8 or not (DESDE <= e[0] <= hoje.year) or not e[2] or e[5] < 0 or e[6] < 0: return f"emenda estranha: {e[:3]}"
        for p in P:
            if not re.fullmatch(r"\d{14}", p[0]) or p[2] <= 0 or not p[5]: return f"entidade estranha: {p[:2]}"
            if any(not (str(DESDE) <= x[0] <= hoje.isoformat()) for x in p[5]): return f"pagamento com data estranha: {p[1]}"
        txt = json.dumps(d, ensure_ascii=False)
        if CPF.search(re.sub(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}", "", txt)): return "apareceu um número com cara de CPF"
        nomes = dict(VER)
        sem = sum(1 for e in E if not e[2] or e[2][0] not in nomes)
        if sem > 0.1 * len(E): return f"muitas emendas sem vereador reconhecido ({sem})"
    except (KeyError, IndexError, TypeError, ValueError) as e: return f"formato inesperado ({e})"
    return None
