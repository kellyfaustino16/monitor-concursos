import json, os, re, hashlib, datetime as dt, requests, feedparser, yaml
from bs4 import BeautifulSoup

CFG = yaml.safe_load(open("config.yaml", encoding="utf-8"))
HOJE = dt.date.today()
H = {"User-Agent": "Mozilla/5.0 (monitor-concursos pessoal)"}
DATA = "data/concursos.json"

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
                    itens[e.link] = {"titulo": e.title, "link": e.link}
            else:
                s = BeautifulSoup(get(f["url"]).text, "html.parser")
                for a in s.find_all("a", href=re.compile(f["link_regex"])):
                    itens[a["href"]] = {"titulo": a.get_text(" ", strip=True), "link": a["href"]}
        except Exception as ex:
            print("Falha na fonte", f["nome"], ex)
    return list(itens.values())

def datas(trecho):
    out = []
    for d, m, a in re.findall(r"(\d{1,2})/(\d{1,2})/(\d{4})", trecho):
        try: out.append(dt.date(int(a), int(m), int(d)))
        except ValueError: pass
    return out

def extrair(it):
    t = BeautifulSoup(get(it["link"]).text, "html.parser").get_text(" ", strip=True)
    low = (it["titulo"] + " " + t).lower()
    sal = [float(v.replace(".", "").replace(",", ".")) for v in re.findall(r"R\$\s?([\d\.]+,\d{2})", t)]
    sal = [s for s in sal if 1000 <= s <= 80000]
    insc = []
    for m in re.finditer(r"inscri", t, re.I):
        insc += datas(t[m.start():m.start() + 220])
    prova = []
    for m in re.finditer(r"prova", t, re.I):
        prova += datas(t[m.start():m.start() + 150])
    tl = it["titulo"].lower()
    if "superior" in tl: nivel = "superior"
    elif "médio" in tl or "medio" in tl: nivel = "medio"
    else:
        nivel = "superior" if re.search(r"n[ií]vel superior|ensino superior|gradua", low) else \
                "medio" if re.search(r"n[ií]vel m[eé]dio|ensino m[eé]dio", low) else "?"
    vagas = re.search(r"(\d[\d\.]*)\s+vagas?", t, re.I)
    it.update(
        low=low, nivel=nivel, salario=max(sal) if sal else None,
        insc_ini=min(insc).isoformat() if insc else None,
        insc_fim=max(insc).isoformat() if insc else None,
        prova=min([d for d in prova if d >= HOJE], default=None),
        vagas=vagas.group(1) if vagas else None,
        beneficios=sorted({b for b in CFG["beneficios"] if b in low}),
        qualquer_curso=bool(re.search(r"qualquer (curso|[aá]rea|forma[cç][aã]o)", low)),
    )
    it["prova"] = it["prova"].isoformat() if it["prova"] else None
    return it

def outro_estado(titulo):
    for s in CFG["estados_excluir"]:
        if re.search(rf"\b{s}\b", titulo): return True
    return any(re.search(rf"\b{re.escape(n)}\b", titulo, re.I) for n in CFG["nomes_excluir"])

def categoria(it):
    c, sal, niv = CFG["categorias"], it["salario"], it["nivel"]
    tl = (it["titulo"]).lower()
    def tem(k): return any(p in it["low"] for p in c[k]["palavras"])
    if any(p in tl for p in c["fisioterapia"]["palavras"]): return "Fisioterapia"
    if any(p in tl for p in c["biologia"]["palavras"]): return "Biologia"
    if tem("ti") and niv == "superior" and sal and sal > CFG["salario_ti_min"]: return "TI"
    if tem("administrativo") and niv == "superior" and sal and sal > CFG["salario_adm_min"]: return "Administrativo"
    if niv == "medio" and sal and sal > CFG["salario_medio_min"]: return "Nível médio"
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
            f"💰 Salário: {sal}\n📝 Inscrições: {br(it['insc_ini'])} a {br(it['insc_fim'])}\n"
            f"📅 Prova: {br(it['prova'])}\n👥 Vagas: {it['vagas'] or 'não informado'}\n"
            f"🎁 Benefícios: {', '.join(it['beneficios']) or 'não informado'}\n"
            + ("🎓 Aceita qualquer curso superior\n" if it["qualquer_curso"] else "") + it["link"])

def telegram(texto):
    tok, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("Telegram não configurado (token ou chat id vazio)"); print(texto); return
    r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                      data={"chat_id": chat, "text": texto, "parse_mode": "HTML", "disable_web_page_preview": True})
    print("Telegram:", r.status_code)

def main():
    antigos = {i["link"]: i for i in json.load(open(DATA))["concursos"]} if os.path.exists(DATA) else {}
    brutos = coletar()
    print("Itens coletados:", len(brutos))
    final = []
    for it in brutos:
        if outro_estado(it["titulo"]):
            print("DESCARTADO (outro estado):", it["titulo"]); continue
        try: it = extrair(it)
        except Exception as ex: print("Falha", it["link"], ex); continue
        it["categoria"], it["status"] = categoria(it), status(it)
        if not it["categoria"] or it["status"] == "encerrado":
            print("DESCARTADO:", it["status"], "| nivel", it["nivel"], "| salario", it["salario"], "|", it["titulo"]); continue
        del it["low"]
        it["assinatura"] = hashlib.md5(json.dumps([it[k] for k in ("status", "insc_ini", "insc_fim", "prova", "salario")]).encode()).hexdigest()
        ant = antigos.get(it["link"])
        if not ant or ant["assinatura"] != it["assinatura"]:
            telegram(msg(it, novo=not ant))
        final.append(it)
    print("Aprovados:", len(final))
    final.sort(key=lambda i: i["insc_fim"] or "9999")
    json.dump({"atualizado": dt.datetime.now().isoformat(timespec="minutes"), "concursos": final},
              open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

main()
