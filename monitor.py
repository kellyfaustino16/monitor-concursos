import json, os, re, time, hashlib, datetime as dt, requests, yaml
from urllib.parse import urljoin
from bs4 import BeautifulSoup

CFG = yaml.safe_load(open("config.yaml", encoding="utf-8"))
K = CFG["cargos"]
HOJE = dt.date.today()
H = {"User-Agent": "Mozilla/5.0 (monitor-concursos pessoal)"}
DATA = "data/concursos.json"
NOTICIA = re.compile(r"\b\d{2,}\s*(mil\s+)?(concursos|editais|[óo]rg[ãa]os)\b|somam|nesta\s+(segunda|ter[çc]a|quarta|quinta|sexta|s[áa]bado|domingo)|"
                     r"\d+[ªa]\s+semana|semana de|agenda|calend[áa]rio|ranking|resumo|confira (os )?concursos|veja (os )?concursos", re.I)

def get(url):
    r = requests.get(url, headers=H, timeout=30)
    r.raise_for_status()
    return r

def num(s):
    m = re.search(r"R\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)", s or "")
    if not m: return None
    v = float(m.group(1).replace(".", "").replace(",", "."))
    return v if v >= 1000 else None          # ignora valores por hora-aula, taxas etc.

def dia(s):
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", s or "")
    try: return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat() if m else None
    except ValueError: return None

def listar(f):
    t = BeautifulSoup(get(f["url"]).text, "html.parser").find("table")   # 1ª tabela = concursos abertos
    out = []
    for tr in (t.find_all("tr") if t else []):
        a = tr.find("a", href=True)
        if not a: continue
        cel = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        nivel = re.search(r"N[ií]vel:\s*(.+)", cel[0]) if cel else None
        titulo = a.get_text(" ", strip=True)
        uf = f["uf"]
        if uf == "DF":      # órgão federal sediado em Brasília = Nacional; do contrário, DF local
            uf = "Nacional" if any(p in titulo.lower() for p in K["federal_df"]) else "DF"
        out.append({"titulo": titulo, "link": urljoin(f["url"], a["href"]), "uf": uf,
                    "nivel": nivel.group(1).strip() if nivel else "", "lista_fim": dia(cel[1]) if len(cel) > 1 else None,
                    "lista_sal": num(cel[3]) if len(cel) > 3 else None})
    return out

def coletar():
    itens = {}
    for f in CFG["fontes"]:
        try:
            for it in listar(f): itens[it["link"]] = it
        except Exception as ex:
            print("Falha na fonte", f["nome"], ex)
    for u in CFG.get("links_extras") or []:      # editais que você quer acompanhar mesmo fora da lista do site
        try:
            h1 = BeautifulSoup(get(u["url"]).text, "html.parser").find("h1")
            itens.setdefault(u["url"], {"titulo": h1.get_text(" ", strip=True) if h1 else u["url"], "link": u["url"],
                             "uf": u.get("uf", "Nacional"), "nivel": u.get("nivel", "Superior"), "lista_fim": None, "lista_sal": None})
        except Exception as ex:
            print("Falha no link extra", u["url"], ex)
    return list(itens.values())

def tabela_cargos(soup):
    for tb in soup.find_all("table"):
        rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])] for tr in tb.find_all("tr")]
        if len(rows) > 1 and rows[0] and rows[0][0].lower().startswith("cargo") and any("sal" in h.lower() for h in rows[0]):
            h = [x.lower() for x in rows[0]]
            ic = 0
            ir = next((i for i, x in enumerate(h) if "requisit" in x), None)
            isl = next(i for i, x in enumerate(h) if "sal" in x)
            iv = next((i for i, x in enumerate(h) if "vaga" in x), None)
            return [{"cargo": r[ic], "req": r[ir] if ir is not None and len(r) > ir else "",
                     "vagas": r[iv] if iv is not None and len(r) > iv else "", "salario": num(r[isl]) if len(r) > isl else None}
                    for r in rows[1:] if len(r) > isl]
    return []

def lista_cargos(soup):
    """Páginas sem tabela: listas 'Nível superior completo' + itens 'Cargo (12)'."""
    nivel, out = None, []
    for ln in soup.get_text("\n", strip=True).split("\n"):
        if re.match(r"^N[ií]vel\s+\w", ln, re.I) and "(" not in ln and len(ln) < 60 and ":" not in ln:
            nivel = ln.strip(); continue
        c = re.match(r"^(.{3,90}?)\s*\((\d+|cr)\)$", ln, re.I)
        if c and nivel:
            out.append({"cargo": c.group(1).strip(), "req": nivel, "vagas": c.group(2).upper(), "salario": None})
        elif nivel and re.match(r"^(Como ser[aã]o|Sobre o autor|Edital e documentos)", ln, re.I):
            break
    return out

def ti_nome(c):
    """Nome do cargo é de TI/Dados? Siglas curtas (TI, TIC, BI, dados) só valem como palavra inteira."""
    if re.search(r"\b(ti|tic|bi|dba|dados)\b", c): return True
    longos = [p for p in K["ti_cargo"] if len(p) > 4 and p not in ("dados", "sistemas", "tecnologia", "informática", "informatica", "cloud")]
    return any(p in c for p in longos) or bool(re.search(r"\b(analista|especialista|engenheiro|arquiteto|tecnologista|perito)\b.*\b(sistemas|tecnologia|inform[aá]tica|computa[cç][aã]o|software|redes)\b", c))

def classificar(cargo, req, sal, fallback=None):
    c, tx = cargo.lower(), (cargo + " " + req).lower()
    sup = bool(re.search(r"superior|gradua|licenciatura|bacharel", tx))
    medio = bool(re.search(r"m[eé]dio|t[eé]cnico", req.lower())) and not sup
    cats = []
    if any(p in c for p in K["fisioterapia"]): cats.append("Fisioterapia")
    if any(p in c for p in K["enfermagem"]) and not any(p in c for p in K["enfermagem_excluir"]): cats.append("Enfermagem")
    if any(p in tx for p in K["biologia"]): cats.append("Biologia")
    ref = sal or fallback          # sem salário do cargo: usa o maior do edital (só se já passar do piso)
    if sup and ref and ref > CFG["salario_ti_min"] and not re.search(r"professor|docente|magist[ée]rio", c) and (
            any(p in c for p in K["ti"]) or ti_nome(c) or ("analista" in c and any(p in req.lower() for p in K["ti_formacao"]))):
        cats.append("TI")
    adm_ok = any(p in c for p in (K["adm_cargo"] if sal else K["adm_cargo_estrito"]))   # sem salário do cargo: nome mais restrito
    if sup and ref and ref > CFG["salario_adm_min"] and adm_ok \
            and any(p in req.lower() for p in K["adm_formacao"]):
        cats.append("Administrativo")
    if medio and sal and sal > CFG["salario_medio_min"]: cats.append("Nível médio")
    return cats

def extrair(it):
    soup = BeautifulSoup(get(it["link"]).text, "html.parser")
    cargos = tabela_cargos(soup) or lista_cargos(soup)
    texto = re.split(r"Not[ií]cias relacionadas|Sobre o autor", soup.get_text(" ", strip=True))[0]
    def rot(p):
        m = re.search(p + r"\s*:?\s*(\d{2}/\d{2}/\d{4})", texto, re.I)
        return dia(m.group(1)) if m else None
    ini = rot(r"Abertura\s+(?:das\s+)?inscri[çc][õo]es")
    fim_rot = rot(r"Encerra(?:mento)?\s+(?:das\s+)?inscri[çc][õo]es")
    fim = fim_rot or it["lista_fim"]
    prova = rot(r"Data\s+da\s+prova")
    vg = re.search(r"Total de vagas\s*([\d\.]+|Cadastro)", texto, re.I)
    sal_ed = num((re.search(r"Sal[aá]rios?\s+at[eé]\s*(R\$\s*[\d\.,]+)", texto, re.I) or [None, ""])[1]) or it["lista_sal"]
    achados, confirmado = [], any(c["salario"] for c in cargos)
    for c in cargos:
        for cat in classificar(c["cargo"], c["req"], c["salario"], sal_ed if not c["salario"] else None):
            achados.append({"categoria": cat, "cargo": c["cargo"], "requisito": c["req"], "salario": c["salario"], "vagas": c["vagas"]})
    if not cargos:                                   # página sem cargos listados: título + salário da lista + texto
        for cat in classificar(it["titulo"], it["nivel"] + " " + texto[:600], sal_ed):
            achados.append({"categoria": cat, "cargo": it["titulo"], "requisito": it["nivel"], "salario": sal_ed, "vagas": ""})
        for cat, ch in (("Fisioterapia", "fisioterapia"), ("Enfermagem", "enfermagem"), ("Biologia", "biologia")):
            kw = next((p for p in K[ch] if p in texto.lower()), None)
            if kw and not any(a["categoria"] == cat for a in achados):
                achados.append({"categoria": cat, "cargo": kw.capitalize() + " (citado no edital)", "requisito": "", "salario": None, "vagas": ""})
        tl = texto.lower()    # TI: sem lista de cargos, vale se o edital cita cargo de TI e o maior salário passa do piso
        kw = next((p for p in K["ti"] if p in tl), None)
        docente = re.search(r"professor|docente|magist[ée]rio", it["titulo"].lower())   # área de disciplina não é cargo de TI
        if kw and not docente and sal_ed and sal_ed > CFG["salario_ti_min"] and "superior" in (it["nivel"] + " " + tl[:600]).lower() \
                and not any(a["categoria"] == "TI" for a in achados):
            achados.append({"categoria": "TI", "cargo": kw.capitalize() + " (citado no edital)", "requisito": it["nivel"], "salario": None, "vagas": ""})
    foco = next((o for o in K.get("orgaos_foco", []) if re.search(r"\b" + re.escape(o) + r"\b", it["titulo"].lower() + " " + texto[:300].lower())), None)
    docente_f = re.search(r"professor|docente|magist[ée]rio", it["titulo"].lower())
    if foco and not cargos:    # órgão acompanhado sem lista de cargos: o cargo real do texto vale mais que um "(citado no edital)"
        achados = [a for a in achados if not (a["categoria"] == "TI" and "(citado no edital)" in a["cargo"])]
    if foco and not docente_f and sal_ed and sal_ed > CFG["salario_adm_min"] and not any(a["categoria"] in ("TI", "Administrativo") for a in achados):
        if cargos:
            for c in cargos:
                if re.search(r"superior|gradua|licenciatura|bacharel", (c["cargo"] + " " + c["req"]).lower()) and (c["salario"] or sal_ed) > CFG["salario_adm_min"]:
                    achados.append({"categoria": "Administrativo", "cargo": c["cargo"], "requisito": c["req"], "salario": c["salario"], "vagas": c["vagas"]})
        elif "superior" in (it["nivel"] + " " + texto[:800]).lower():
            mc = re.search(r"cargos? (?:de|d[oa]s?) ([A-ZÀ-Ú][^.,;:\n]{5,90}?)(?: da | do | de carreira|\.|,| com )", texto)
            nome = mc.group(1) if mc else it["titulo"]
            cat = (classificar(nome, it["nivel"] + " superior", sal_ed) or ["Administrativo"])[0]
            achados.append({"categoria": cat, "cargo": nome + " (órgão acompanhado)", "requisito": it["nivel"], "salario": sal_ed, "vagas": vg.group(1) if vg else ""})
    ordem = ["Fisioterapia", "Enfermagem", "Biologia", "TI", "Administrativo", "Nível médio"]
    cats = sorted({a["categoria"] for a in achados}, key=ordem.index)
    sals = [a["salario"] for a in achados if a["salario"]]
    low = texto.lower()
    it.update(estruturado=bool(fim_rot or cargos), insc_ini=ini, insc_fim=fim, prova=prova, vagas=vg.group(1) if vg else None,
              cargos=achados, categorias=cats, categoria=cats[0] if cats else None,
              salario=max(sals) if sals else sal_ed,
              salario_rotulo="maior salário dos cargos de interesse" if sals and confirmado else "maior salário do edital (conferir o cargo)",
              beneficios=sorted({b for b in CFG["beneficios"] if b in low}),
              qualquer_curso=any(re.search(r"qualquer (curso|[aá]rea|forma[cç][aã]o)", a["requisito"].lower()) for a in achados))
    return it

def status(it):
    ini, fim = it["insc_ini"], it["insc_fim"]
    if not fim: return "sem data"
    if dt.date.fromisoformat(fim) < HOJE: return "encerrado"
    if ini and dt.date.fromisoformat(ini) > HOJE: return "edital publicado"
    return "inscrições abertas"

def br(d): return dt.date.fromisoformat(d).strftime("%d/%m/%Y") if d else "não informada"
def brl(v): return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if v else "não informado"

def msg(it, novo):
    linhas = "\n".join(f"  • {a['cargo']} ({a['categoria']}): {brl(a['salario'])} — {a['requisito'] or 'requisito não informado'}"
                       for a in it["cargos"][:8])
    return (f"{'🆕' if novo else '🔄'} <b>{it['titulo']}</b>\nÁreas: {', '.join(it['categorias'])} | {it['uf']}\n"
            f"Situação: <b>{it['status']}</b>\n🎯 Cargos de interesse:\n{linhas}\n"
            f"💰 {it['salario_rotulo'].capitalize()}: {brl(it['salario'])}\n"
            f"📝 Inscrições: {br(it['insc_ini'])} a {br(it['insc_fim'])}\n📅 Prova: {br(it['prova'])}\n"
            f"👥 Vagas do edital: {it['vagas'] or 'não informado'}\n🎁 Benefícios: {', '.join(it['beneficios']) or 'não informado'}\n"
            + ("🎓 Aceita qualquer curso superior\n" if it["qualquer_curso"] else "") + it["link"])

def telegram(texto):
    tok, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("Telegram não configurado"); print(texto); return
    r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                      data={"chat_id": chat, "text": texto[:4000], "parse_mode": "HTML", "disable_web_page_preview": True})
    print("Telegram:", r.status_code)

def main():
    antigos = {i["link"]: i for i in json.load(open(DATA))["concursos"]} if os.path.exists(DATA) else {}
    brutos = coletar()
    print("Concursos abertos listados:", len(brutos))
    final = []
    for it in brutos:
        if it["lista_fim"] and it["lista_fim"] < HOJE.isoformat():
            continue
        if NOTICIA.search(it["titulo"]):
            print("DESCARTADO (notícia/resumo):", it["titulo"]); continue
        try: it = extrair(it); time.sleep(0.4)
        except Exception as ex: print("Falha", it["link"], ex); continue
        it["status"] = status(it)
        if not it["estruturado"]:
            print("DESCARTADO (sem edital/cargos na página, provável notícia):", it["titulo"]); continue
        if it["status"] not in ("inscrições abertas", "edital publicado") or not it["categorias"]:
            print("DESCARTADO:", it["status"], "|", it["titulo"]); continue
        it["assinatura"] = hashlib.md5(json.dumps([it["status"], it["insc_ini"], it["insc_fim"], it["prova"],
                          [(a["categoria"], a["cargo"], a["salario"]) for a in it["cargos"]]], default=str).encode()).hexdigest()
        ant = antigos.get(it["link"])
        if not ant or ant["assinatura"] != it["assinatura"]:
            telegram(msg(it, novo=not ant))
        final.append(it)
    print("Aprovados:", len(final))
    final.sort(key=lambda i: i["insc_fim"] or "9999")
    json.dump({"atualizado": dt.datetime.now().isoformat(timespec="minutes"), "concursos": final},
              open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main()
