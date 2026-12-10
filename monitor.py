import json, os, re, hashlib, datetime as dt, requests, feedparser, yaml
from bs4 import BeautifulSoup

CFG = yaml.safe_load(open("config.yaml", encoding="utf-8"))
HOJE = dt.date.today()
H = {"User-Agent": "Mozilla/5.0 (monitor-concursos pessoal)"}
DATA = "data/concursos.json"

MESES = {"janeiro":1,"fevereiro":2,"março":3,"marco":3,"abril":4,"maio":5,"junho":6,"julho":7,
         "agosto":8,"setembro":9,"outubro":10,"novembro":11,"dezembro":12}
MES = r"(janeiro|fevereiro|março|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro)"
RANGE = re.compile(rf"(\d{{1,2}})(?:º)?(?:\s+de\s+{MES})?(?:\s+de\s+(\d{{4}}))?\s*(?:a|à|até|e|ao dia)\s*(\d{{1,2}})(?:º)?\s+de\s+{MES}(?:\s+de\s+(\d{{4}}))?", re.I)
UNICA = re.compile(rf"(\d{{1,2}})(?:º)?\s+de\s+{MES}(?:\s+de\s+(\d{{4}}))?", re.I)

def get(url):
    r = requests.get(url, headers=H, timeout=30)
    r.raise_for_status()
    return r

def coletar():
    itens = {}
    for f in CFG["fontes"]:
        try:
            if f["tipo"] == "rss":
                for e in feedparser.parse(get(f["url"]).content).entries[:60]:
                    pub = dt.datetime(*e.published_parsed[:6]).isoformat() if e.get("published_parsed") else ""
                    itens[e.link] = {"titulo": e.title, "link": e.link, "resumo": e.get("summary", ""), "pub": pub}
            else:
                s = BeautifulSoup(get(f["url"]).text, "html.parser")
                for a in s.find_all("a", href=re.compile(f["link_regex"])):
                    itens[a["href"]] = {"titulo": a.get_text(" ", strip=True), "link": a["href"], "resumo": ""}
        except Exception as ex:
            print("Falha na fonte", f["nome"], ex)
    return list(itens.values())

def mk(d, m, y=None):
    try:
        if y: return dt.date(int(y), m, int(d))
        for ano in (HOJE.year, HOJE.year + 1, HOJE.year - 1):
            c = dt.date(ano, m, int(d))
            if -45 <= (c - HOJE).days <= 320: return c
        return dt.date(HOJE.year, m, int(d))
    except ValueError:
        return None

def periodo(tr):
    """Retorna (inicio, fim) de um trecho com datas por extenso ou dd/mm/aaaa."""
    m = RANGE.search(tr)
    if m:
        d1, m1, y1, d2, m2, y2 = m.groups()
        mm2 = MESES[m2.lower()]; mm1 = MESES[m1.lower()] if m1 else mm2
        yf = int(y2) if y2 else None
        yi = int(y1) if y1 else ((yf - (1 if mm1 > mm2 else 0)) if yf else None)
        a, b = mk(d1, mm1, yi), mk(d2, mm2, yf)
        if a and b: return a, b
    nums = re.findall(r"(\d{1,2})/(\d{1,2})/(\d{4})", tr)
    if len(nums) >= 2:
        a, b = mk(nums[0][0], int(nums[0][1]), nums[0][2]), mk(nums[1][0], int(nums[1][1]), nums[1][2])
        if a and b: return a, b
    return None

def unica(tr):
    m = UNICA.search(tr)
    if m: return mk(m.group(1), MESES[m.group(2).lower()], m.group(3))
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", tr)
    if m: return mk(m.group(1), int(m.group(2)), m.group(3))

def extrair(it):
    corpo = BeautifulSoup(get(it["link"]).text, "html.parser").get_text(" ", strip=True)
    corpo = re.split(r"Coment[aá]rios|Veja também", corpo)[0]
    t = it.get("resumo", "") + " " + corpo
    low = (it["titulo"] + " " + t).lower()
    sal = []
    for v in re.findall(r"R\$\s?(\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+(?:,\d{2})?)", t):
        try: sal.append(float(v.replace(".", "").replace(",", ".")))
        except ValueError: pass
    sal = [x for x in sal if 1000 <= x <= 80000]
    ini = fim = None
    jan = [t[m.start():m.start() + 170] for m in re.finditer(r"inscri", t, re.I)]
    for w in jan:
        p = periodo(w)
        if p: ini, fim = p; break
    if not fim:
        for w in jan:
            m = re.search(r"at[eé]\s+(.{0,40})", w, re.I)
            d = unica(m.group(1)) if m else None
            if d: fim = d; break
    prova = None
    for m in re.finditer(r"prova", t, re.I):
        d = unica(t[m.start():m.start() + 140])
        if d and d >= HOJE: prova = d; break
    niv = []
    if re.search(r"(n[ií]veis?|ensino)[^.]{0,80}m[eé]dio|n[ií]vel m[eé]dio", low): niv.append("medio")
    if re.search(r"(n[ií]veis?|ensino)[^.]{0,80}superior|n[ií]vel superior|ensino superior|gradua[cç][aã]o", low): niv.append("superior")
    vagas = re.search(r"(\d[\d\.]*)\s+vagas?", t, re.I)
    ed = re.search(r"edital\s*(?:n[ºo°\.]*\s*)?(\d{1,4})\s*/\s*(\d{4})", t, re.I)
    it.update(
        low=low, edital=f"{ed.group(1)}/{ed.group(2)}" if ed else None, niveis=niv, nivel=" e ".join(niv) or "não identificado",
        salario=max(sal) if sal else None,
        insc_ini=ini.isoformat() if ini else None, insc_fim=fim.isoformat() if fim else None,
        prova=prova.isoformat() if prova else None,
        vagas=vagas.group(1) if vagas else None,
        beneficios=sorted({b for b in CFG["beneficios"] if b in low}),
        qualquer_curso=bool(re.search(r"qualquer (curso|[aá]rea|forma[cç][aã]o)", low)),
    )
    return it

def outro_estado(titulo):
    for s in CFG["estados_excluir"]:
        if re.search(rf"\b{s}\b", titulo): return True
    return any(re.search(rf"\b{re.escape(n)}\b", titulo, re.I) for n in CFG["nomes_excluir"])

def categoria(it):
    c, sal, nv, low = CFG["categorias"], it["salario"], it["niveis"], it["low"]
    def tem(k): return any(p in low for p in c[k]["palavras"])
    if tem("fisioterapia"): return "Fisioterapia"
    if tem("biologia"): return "Biologia"
    if tem("ti") and "superior" in nv and sal and sal > CFG["salario_ti_min"]: return "TI"
    if tem("administrativo") and "superior" in nv and sal and sal > CFG["salario_adm_min"]: return "Administrativo"
    if "medio" in nv and sal and sal > CFG["salario_medio_min"]: return "Nível médio"
    return None

def status(it):
    ini, fim = it["insc_ini"], it["insc_fim"]
    if fim and dt.date.fromisoformat(fim) < HOJE: return "encerrado"
    if ini and dt.date.fromisoformat(ini) > HOJE: return "edital publicado"
    return "inscrições abertas" if fim else "conferir datas"

def br(d): return dt.date.fromisoformat(d).strftime("%d/%m/%Y") if d else "não informada"

def msg(it, novo):
    sal = f"R$ {it['salario']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if it["salario"] else "não informado"
    return (f"{'🆕' if novo else '🔄'} <b>{it['titulo']}</b>\n"
            f"Área: {it['categoria']} | Nível: {it['nivel']}\nSituação: <b>{it['status']}</b>\n"
            f"💰 Maior salário do edital: {sal}\n📝 Inscrições: {br(it['insc_ini'])} a {br(it['insc_fim'])}\n"
            f"📅 Prova: {br(it['prova'])}\n👥 Vagas: {it['vagas'] or 'não informado'}\n"
            f"🎁 Benefícios: {', '.join(it['beneficios']) or 'não informado'}\n"
            + ("🎓 Aceita qualquer curso superior\n" if it["qualquer_curso"] else "") + it["link"])

def telegram(texto):
    tok, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not tok: print(texto); return
    requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                  data={"chat_id": chat, "text": texto, "parse_mode": "HTML", "disable_web_page_preview": True})

UFS = set(CFG["estados_excluir"]) | {"MG"}

def chave(titulo):
    """Identifica o concurso (órgão + UF) para juntar várias matérias sobre ele."""
    t = re.sub(r"^(novo\s+)?(concurso|processo seletivo|edital)(\s+p[úu]blico)?(\s+(do|da|de|dos|das))?\s+", "", titulo.strip(), flags=re.I)
    w = t.split()
    for n, p in enumerate(w):
        if p.strip(",:;.") in UFS:
            return re.sub(r"\W+", " ", " ".join(w[:n + 1]).lower()).strip()
    for p in w:
        if p.isupper() and len(p.strip(",:;.")) >= 3:
            return p.strip(",:;.").lower()
    nome = []
    for p in w[:5]:
        if p[0].isupper() or (nome and p.lower() in ("de", "da", "do", "dos", "das", "e")): nome.append(p)
        else: break
    return re.sub(r"\W+", " ", " ".join(nome or w[:2]).lower()).strip()

def main():
    antigos = {i.get("chave", i["link"]): i for i in json.load(open(DATA))["concursos"]} if os.path.exists(DATA) else {}
    brutos = coletar()
    print("Itens coletados:", len(brutos))
    grupos = {}
    for it in brutos:
        if outro_estado(it["titulo"]):
            print("DESCARTADO (outro estado):", it["titulo"]); continue
        grupos.setdefault(chave(it["titulo"]), []).append(it)
    final = []
    for k, itens in grupos.items():
        itens.sort(key=lambda i: i.get("pub", ""), reverse=True)  # mais recente primeiro
        vistos = {}
        for it in itens[:8]:
            try: it = extrair(it)
            except Exception as ex: print("Falha", it["link"], ex); continue
            it["categoria"], it["status"] = categoria(it), status(it)
            if not (it["categoria"] and it["status"] in ("inscrições abertas", "edital publicado")):
                print("DESCARTADO:", it["status"], "| categoria", it["categoria"], "| salario", it["salario"], "|", it["titulo"]); continue
            sub = it["edital"] or it["insc_ini"] or it["insc_fim"]
            if sub in vistos: continue          # matéria mais antiga do mesmo edital
            vistos[sub] = it
        for sub, it in vistos.items():
            ck = f"{k}|{sub}"
            del it["low"]; it["chave"] = ck
            it["assinatura"] = hashlib.md5(json.dumps([it[x] for x in ("status", "insc_ini", "insc_fim", "prova", "salario")]).encode()).hexdigest()
            ant = antigos.get(ck)
            if not ant or ant["assinatura"] != it["assinatura"]:
                telegram(msg(it, novo=not ant))
            final.append(it)
    print("Aprovados:", len(final))
    final.sort(key=lambda i: i["insc_fim"] or "9999")
    json.dump({"atualizado": dt.datetime.now().isoformat(timespec="minutes"), "concursos": final},
              open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

main()
