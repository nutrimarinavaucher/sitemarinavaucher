#!/usr/bin/env python3
"""Gera o site estático em site/ a partir de src/.

Uso:
  .venv/bin/python build.py          gera o site
  .venv/bin/python build.py serve    gera e abre um servidor local em http://localhost:8000
"""
import datetime
import hashlib
import html
import json
import re
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageFilter

SITE = "https://marinavaucher.com.br"
NOME = "Marina Vaucher Nutricionista"
ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
OUT = ROOT / "site"
HOJE = datetime.date.today().isoformat()
WEBP_QUALIDADE = 80
LARGURA_PEQUENA = 480
OG_LARGURA_MAX = 1200

# E-book Festas com Equilíbrio (página /guia-de-final-de-ano)
GUIA_CHECKOUT = "https://pay.kiwify.com.br/nsO0TcQ"
GUIA_PRECO = "R$ 27,90"

MESES = ["", "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]


def ler(p):
    return (SRC / p).read_text(encoding="utf-8")


def gravar(rel, texto):
    p = OUT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto, encoding="utf-8")


def esc(s):
    return html.escape(s, quote=True)


def sem_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def jsonld(obj):
    return '<script type="application/ld+json">%s</script>' % json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- imagens

TAMANHOS = {}  # nome -> (largura, altura)


def otimizar_imagens():
    """Cada src/img/x.jpg vira site/img/x.webp (largura original) e x-480.webp."""
    destino = OUT / "img"
    destino.mkdir(parents=True, exist_ok=True)
    for jpg in sorted((SRC / "img").glob("*.jpg")):
        with Image.open(jpg) as im:
            im = im.convert("RGB")
            TAMANHOS[jpg.stem] = im.size
            alvos = [(destino / (jpg.stem + ".webp"), im.width)]
            if im.width > LARGURA_PEQUENA:
                alvos.append((destino / ("%s-%d.webp" % (jpg.stem, LARGURA_PEQUENA)), LARGURA_PEQUENA))
            for alvo, largura in alvos:
                if alvo.exists() and alvo.stat().st_mtime >= jpg.stat().st_mtime:
                    continue
                img = im if largura == im.width else im.resize((largura, round(im.height * largura / im.width)), Image.LANCZOS)
                img.save(alvo, "WEBP", quality=WEBP_QUALIDADE, method=6)


def posicao_y(pos):
    """'50% 32%' -> 0.32"""
    partes = pos.split()
    return float(partes[1].rstrip("%")) / 100 if len(partes) > 1 else 0.5


def imagem_og(nome_saida, foto, pos):
    """Recorte 1,91:1 (padrão do WhatsApp/Facebook) sem ampliar a foto."""
    alvo = OUT / "img" / "og" / (nome_saida + ".jpg")
    alvo.parent.mkdir(parents=True, exist_ok=True)
    origem = SRC / "img" / foto
    with Image.open(origem) as im:
        im = im.convert("RGB")
        w = min(im.width, OG_LARGURA_MAX)
        escala = w / im.width
        im = im.resize((w, round(im.height * escala)), Image.LANCZOS) if escala != 1 else im
        h = round(w / 1.91)
        topo = round((im.height - h) * posicao_y(pos))
        im.crop((0, topo, w, topo + h)).save(alvo, "JPEG", quality=84, optimize=True, progressive=True)
        return "%s/img/og/%s.jpg" % (SITE, nome_saida), w, h


def tamanhos_para(classe):
    if "post-card" in classe or classe == "art":
        return "(max-width: 520px) 100vw, (max-width: 980px) 50vw, 280px"
    if "thumb" in classe:
        return "(max-width: 600px) 100vw, (max-width: 1100px) 50vw, 280px"
    if "post-cover" in classe or "inline-photo" in classe:
        return "(max-width: 760px) 100vw, 720px"
    if "round" in classe:
        return "200px"
    return "(max-width: 900px) 100vw, 480px"


def trocar_imagens(doc, prioritarias):
    """Troca <img src="/img/x.jpg"> por WebP com srcset e carregamento tardio.

    prioritarias: quantas imagens do início da página carregam imediatamente
    (a primeira delas com fetchpriority="high")."""
    contador = [0]

    def troca(m):
        nome, resto = m.group(1), m.group(2)
        antes = doc[max(0, m.start() - 120):m.start()]
        classe = re.findall(r'class="([^"]*)"', antes)
        classe = classe[-1] if classe else ""
        w, _ = TAMANHOS[nome]
        srcset = "/img/%s.webp %dw" % (nome, w)
        if w > LARGURA_PEQUENA:
            srcset = "/img/%s-%d.webp %dw, " % (nome, LARGURA_PEQUENA, LARGURA_PEQUENA) + srcset
        i = contador[0]
        contador[0] += 1
        if i < prioritarias:
            carga = ' fetchpriority="high"' if i == 0 else ""
        else:
            carga = ' loading="lazy" decoding="async"'
        return '<img src="/img/%s.webp" srcset="%s" sizes="%s"%s%s>' % (nome, srcset, tamanhos_para(classe), resto, carga)

    return re.sub(r'<img src="/img/([a-z0-9-]+)\.jpg"([^>]*)>', troca, doc)


COR_MARCA = (0x92, 0x34, 0x00)  # marrom das logos da Marina (#923400)


def recortar_marca(arquivo):
    """Logo original (fundo branco) -> recorte justo com fundo transparente na cor da marca."""
    with Image.open(SRC / "marca" / arquivo) as im:
        azul = im.convert("RGB").getchannel("B")
    # Sobre fundo branco, o canal azul vai de 255 (fundo) a 0 (traço #923400): vira a transparência.
    alfa = azul.point(lambda v: 255 - v)
    x0, y0, x1, y1 = alfa.point(lambda v: 255 if v > 8 else 0).getbbox()
    folga = 3
    alfa = alfa.crop((x0 - folga, y0 - folga, x1 + folga, y1 + folga))
    out = Image.new("RGBA", alfa.size, COR_MARCA + (0,))
    out.putalpha(alfa)
    return out


def icones():
    """Logo do cabeçalho e ícones (favicon, iPhone, Android) a partir das logos da Marina em src/marca/."""
    destino = OUT / "img" / "marca"
    destino.mkdir(parents=True, exist_ok=True)
    logo = recortar_marca("logo-original.png")
    logo.save(destino / "logo.png", optimize=True)
    mono = recortar_marca("monograma-original.png")
    mono.save(destino / "monograma.png", optimize=True)

    # Na aba do navegador (16 a 64 px) os traços finos somem: só ali o monograma ganha traço mais grosso.
    mono_aba = mono.copy()
    mono_aba.putalpha(mono.getchannel("A").filter(ImageFilter.MaxFilter(9)))

    def icone(tam, ocupacao, m=mono):
        fundo = Image.new("RGBA", (tam, tam), (255, 255, 255, 255))
        largura = round(tam * ocupacao)
        m = m.resize((largura, round(m.height * largura / m.width)), Image.LANCZOS)
        fundo.alpha_composite(m, ((tam - m.width) // 2, (tam - m.height) // 2))
        return fundo

    icone(256, 0.9, mono_aba).save(OUT / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    icone(64, 0.9, mono_aba).save(OUT / "favicon-64.png")
    icone(180, 0.62).convert("RGB").save(OUT / "apple-touch-icon.png")
    icone(192, 0.62).convert("RGB").save(OUT / "icon-192.png")
    icone(512, 0.62).convert("RGB").save(OUT / "icon-512.png")
    gravar("site.webmanifest", json.dumps({
        "name": NOME, "short_name": "Marina Vaucher", "lang": "pt-BR", "start_url": "/",
        "display": "browser", "background_color": "#ffffff", "theme_color": "#ffffff",
        "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}],
    }, ensure_ascii=False, indent=2) + "\n")


# ---------------------------------------------------------------- páginas

def pagina(caminho, titulo, descricao, conteudo, og, ld=(), tipo="website", extra_head="",
           prioritarias=1, indexar=True, artigo=None):
    url = SITE + caminho
    og_url, og_w, og_h, og_alt = og
    head = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">',
        "<title>%s</title>" % esc(titulo),
        '<meta name="description" content="%s">' % esc(descricao),
    ]
    if indexar:
        head.append('<link rel="canonical" href="%s">' % url)
    else:
        head.append('<meta name="robots" content="noindex">')
    head += [
        '<meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">',
        '<meta name="theme-color" content="#1a1512" media="(prefers-color-scheme: dark)">',
        '<link rel="icon" href="/favicon.ico" sizes="any">',
        '<link rel="icon" href="/favicon-64.png" type="image/png" sizes="64x64">',
        '<link rel="apple-touch-icon" href="/apple-touch-icon.png">',
        '<link rel="manifest" href="/site.webmanifest">',
        '<meta property="og:locale" content="pt_BR">',
        '<meta property="og:site_name" content="%s">' % NOME,
        '<meta property="og:type" content="%s">' % tipo,
        '<meta property="og:title" content="%s">' % esc(titulo.split(" | ")[0]),
        '<meta property="og:description" content="%s">' % esc(descricao),
        '<meta property="og:url" content="%s">' % url,
        '<meta property="og:image" content="%s">' % og_url,
        '<meta property="og:image:type" content="image/jpeg">',
        '<meta property="og:image:width" content="%d">' % og_w,
        '<meta property="og:image:height" content="%d">' % og_h,
        '<meta property="og:image:alt" content="%s">' % esc(og_alt),
        '<meta name="twitter:card" content="summary_large_image">',
    ]
    if artigo:
        head += ['<meta property="article:published_time" content="%s">' % artigo["data"],
                 '<meta property="article:author" content="Marina Vaucher">',
                 '<meta property="article:section" content="%s">' % esc(artigo["categoria"])]
    head += [
        '<link rel="preconnect" href="https://fonts.googleapis.com">',
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>',
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Lora:ital,wght@0,400;0,500;1,400;1,500&family=Poppins:wght@300;400;500&display=swap">',
        '<link rel="stylesheet" href="%s">' % CSS_URL,
    ]
    head += [jsonld(x) for x in ld]
    if extra_head:
        head.append(extra_head)
    corpo = trocar_imagens(conteudo, prioritarias)
    doc = ("<!doctype html>\n<html lang=\"pt-BR\">\n<head>\n%s\n</head>\n<body>\n\n%s\n<main id=\"inicio\">\n%s\n\n%s</main>\n\n%s\n\n</body>\n</html>\n"
           % ("\n".join(head), CABECALHO, corpo, CONTATO, RODAPE))
    arquivo = "index.html" if caminho == "/" else caminho.strip("/") + ("/index.html" if caminho.endswith("/") else ".html")
    gravar(arquivo, doc)
    if indexar:
        MAPA.append((url, artigo["data"] if artigo else HOJE))


def migalhas(*itens):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": nome, "item": SITE + caminho}
        for i, (nome, caminho) in enumerate(itens)]}


def card(p):
    return ('        <a class="post-card" href="/blog/%s"><div class="art"><img src="/img/%s" alt="" style="object-position:%s"></div>'
            '<span class="meta">%s</span><h3>%s</h3><span class="more">Ler artigo &rarr;</span></a>'
            % (p["slug"], p["imagem_card"], p["posicao_card"], p["categoria"], p["titulo"]))


def perguntas_frequentes(corpo):
    """Pares (pergunta, resposta) da seção <h2>Perguntas frequentes</h2> de um artigo (h3 seguido de p)."""
    m = re.search(r"<h2>Perguntas frequentes</h2>(.*?)(?=<h2>|</div>\s*<div class=\"post-foot\">)", corpo, re.S)
    if not m:
        return []
    return [(sem_tags(q).strip(), sem_tags(r).strip())
            for q, r in re.findall(r"<h3>(.*?)</h3>\s*<p>(.*?)</p>", m.group(1), re.S)]


def carregar_posts():
    posts = json.loads(ler("posts.json"))
    for p in posts:
        corpo = ler("posts/%s.html" % p["slug"])
        p["corpo"] = corpo
        p["titulo"] = re.search(r"<h1>(.*?)</h1>", corpo).group(1)
        p["resumo"] = sem_tags(re.search(r'class="standfirst">(.*?)</p>', corpo, re.S).group(1))
        capa = re.search(r'<div class="art post-cover"><img src="/img/([^"]+)" alt="([^"]*)" style="object-position:([^"]+)"', corpo)
        p["capa"], p["capa_alt"], p["capa_pos"] = capa.groups()
        ano, mes = int(p["data"][:4]), int(p["data"][5:7])
        esperado = "%s de %d" % (MESES[mes], ano)
        if esperado.lower() not in corpo.lower():
            print("AVISO: a data de %s (%s) não bate com a linha de autoria do artigo" % (p["slug"], p["data"]))
    return posts


def construir():
    global CABECALHO, CONTATO, RODAPE, CSS_URL, MAPA
    for item in OUT.glob("*") if OUT.exists() else []:
        if item.name != "img":
            shutil.rmtree(item) if item.is_dir() else item.unlink()
    OUT.mkdir(exist_ok=True)
    MAPA = []

    css = ler("assets/site.css")
    nome_css = "site.%s.css" % hashlib.sha1(css.encode()).hexdigest()[:8]
    gravar("assets/" + nome_css, css)
    CSS_URL = "/assets/" + nome_css
    CABECALHO = ler("partes/cabecalho.html").strip()
    CONTATO = ler("partes/contato.html")
    RODAPE = ler("partes/rodape.html").strip()

    otimizar_imagens()
    icones()
    posts = carregar_posts()
    por_slug = {p["slug"]: p for p in posts}
    areas = json.loads(ler("areas.json"))
    cards = "\n".join(card(p) for p in posts)
    negocio = json.loads(ler("schema/negocio.json"))
    faq = json.loads(ler("schema/faq.json"))
    ref_negocio = {"@type": "MedicalBusiness", "@id": SITE + "/#negocio", "name": NOME,
                   "logo": {"@type": "ImageObject", "url": SITE + "/icon-512.png"}}
    # Autora dos artigos: os mesmos dados de Marina do schema do negócio (CRN, formação, SBRH, redes)
    autora = dict(negocio["founder"], sameAs=negocio.get("sameAs", []))

    # Início
    inicio = ler("inicio.html").replace("{{cards}}", cards)
    og_inicio = imagem_og("inicio", "hero.jpg", "50% 38%") + ("Marina Vaucher, nutricionista em Porto Alegre",)
    antigos = {p["id_antigo"]: p["slug"] for p in posts if p.get("id_antigo")}
    redireciona = ("<script>(function(){var m=%s,h=location.hash.slice(1);if(m[h])location.replace('/blog/'+m[h]);})();</script>"
                   % json.dumps(antigos, separators=(",", ":")))
    site_ld = {"@context": "https://schema.org", "@type": "WebSite", "@id": SITE + "/#site", "name": NOME,
               "url": SITE + "/", "inLanguage": "pt-BR", "publisher": {"@id": SITE + "/#negocio"}}
    pagina("/", "Nutricionista em Porto Alegre | Marina Vaucher · CRN 15651",
           "Marina Vaucher, nutricionista em Porto Alegre (CRN 15651). Fertilidade feminina e masculina, FIV, gestação, emagrecimento e composição corporal. Atendimento presencial e online.",
           inicio, og_inicio, ld=[negocio, faq, site_ld], extra_head=redireciona, prioritarias=2)

    # Blog
    secao_blog = re.search(r'  <section id="blog".*?</section>', inicio, re.S).group(0)
    secao_blog = re.sub(r'<h2 id="blog-title">(.*?)</h2>', r'<h1 id="blog-title">\1</h1>', secao_blog)
    og_blog = imagem_og("blog", "frutas.jpg", "50% 45%") + ("Tigela com morangos, melão e banana",)
    blog_ld = {"@context": "https://schema.org", "@type": "Blog", "name": "Blog " + NOME, "url": SITE + "/blog/",
               "inLanguage": "pt-BR", "publisher": {"@id": SITE + "/#negocio"},
               "blogPost": [{"@type": "Article", "headline": sem_tags(p["titulo"]), "url": "%s/blog/%s" % (SITE, p["slug"]),
                             "datePublished": p["data"]} for p in posts]}
    pagina("/blog/", "Blog de nutrição | Marina Vaucher, nutricionista em Porto Alegre",
           "Textos baseados em evidência sobre fertilidade, gestação, saúde hormonal e metabolismo, por Marina Vaucher, nutricionista em Porto Alegre (CRN 15651).",
           secao_blog, og_blog, ld=[blog_ld, migalhas(("Início", "/"), ("Blog", "/blog/"))], prioritarias=4)

    # Artigos
    for p in posts:
        titulo = sem_tags(p["titulo"])
        descricao = p.get("descricao") or p["resumo"]
        caminho = "/blog/" + p["slug"]
        og = imagem_og(p["slug"], p["capa"], p["capa_pos"]) + (p["capa_alt"],)
        artigo_ld = {"@context": "https://schema.org", "@type": "Article", "headline": titulo, "description": descricao,
                     "image": [og[0], "%s/img/%s" % (SITE, p["capa"].replace(".jpg", ".webp"))],
                     "datePublished": p["data"], "dateModified": p.get("atualizado") or p["data"],
                     "inLanguage": "pt-BR", "articleSection": p["categoria"], "author": autora,
                     "publisher": ref_negocio, "mainEntityOfPage": SITE + caminho}
        lds = [artigo_ld, migalhas(("Início", "/"), ("Blog", "/blog/"), (titulo, caminho))]
        perguntas = perguntas_frequentes(p["corpo"])
        if perguntas:
            lds.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": r}} for q, r in perguntas]})
        pagina(caminho, "%s | Marina Vaucher" % titulo, descricao,
               '<article class="post">\n%s\n</article>\n' % p["corpo"].rstrip(), og,
               ld=lds, tipo="article", artigo=p)

    # Áreas de atuação
    zap = re.search(r'href="(https://wa\.me/[^"]+)"', inicio).group(1)
    for a in areas:
        caminho = "/areas/" + a["slug"]
        relacionados = "\n".join(card(por_slug[s]) for s in a["artigos"])
        # Seções de texto da área (opcionais): lista de {"titulo", "texto"} em areas.json
        corpo_area = ""
        if a.get("secoes"):
            corpo_area = '\n    <div class="post-body">\n%s\n    </div>' % "\n".join(
                "      <h2>%s</h2>\n      <p>%s</p>" % (esc(s["titulo"]), esc(s["texto"])) for s in a["secoes"])
        conteudo = """<article class="post">
  <div class="wrap"><div class="post-inner">
    <a class="back" href="/#atuacao">&larr; Voltar para as áreas de atuação</a>
    <div class="art post-cover"><img src="/img/{imagem}" alt="{alt}" style="object-position:{posicao}"></div>
    <p class="eyebrow">Áreas de atuação</p>
    <h1>{titulo}</h1>
    <p class="standfirst">{texto}</p>
    <p class="tags">{tags}</p>{corpo_area}
  </div></div>
</article>

  <section class="band alt related" aria-labelledby="relacionados-title">
    <div class="wrap">
      <div class="band-head">
        <p class="eyebrow">Blog</p>
        <h2 id="relacionados-title">Leituras <em>relacionadas</em></h2>
      </div>
      <div class="posts">
{cards}
      </div>
      <div class="section-cta">
        <p>Na primeira consulta, a gente define juntos o melhor caminho.</p>
        <a class="btn" href="{zap}" target="_blank" rel="noopener">Agendar consulta <span class="arrow" aria-hidden="true">&rarr;</span></a>
      </div>
    </div>
  </section>
""".format(cards=relacionados, zap=zap, corpo_area=corpo_area, **a)
        og = imagem_og("area-" + a["slug"], a["imagem"], a["posicao"]) + (a["alt"],)
        servico = {"@context": "https://schema.org", "@type": "Service", "name": sem_tags(a["titulo"]),
                   "description": a["texto"], "url": SITE + caminho, "provider": {"@id": SITE + "/#negocio"},
                   "areaServed": [{"@type": "City", "name": "Porto Alegre"}, {"@type": "Country", "name": "Brasil"}]}
        pagina(caminho, a["titulo_seo"], a["descricao"], conteudo, og,
               ld=[servico, migalhas(("Início", "/"), (sem_tags(a["titulo"]), caminho))])

    # Acompanhamento: página de venda do acompanhamento nutricional, fora do menu.
    # Reaproveita blocos da página inicial (áreas, etapas, incluído, planos, depoimentos, dúvidas)
    # para que os textos aprovados fiquem iguais nos dois lugares. Sem fotos da Marina.
    def bloco(padrao):
        m = re.search(padrao, inicio, re.S)
        if not m:
            raise SystemExit("Bloco não encontrado em inicio.html: " + padrao)
        return m.group(0)

    zap_acomp = zap.replace("vim%20pelo%20site", "vim%20pela%20p%C3%A1gina%20de%20acompanhamento%20do%20site")
    pg_areas = bloco(r'<div class="areas">.*?</div>(?=\s*<div class="section-cta">)')
    pg_etapas = bloco(r'<ol class="steps">.*?</ol>')
    pg_incluido = bloco(r'<div class="included">.*?</ul>\s*</div>')
    pg_formatos = bloco(r'<div class="formats">.*?</div>')
    pg_planos = bloco(r'<div class="plans">.*?</article>\s*</div>')
    pg_notas = bloco(r'<div class="notes3 notes2">\s*<div>.*?</div>\s*<div>.*?</div>\s*</div>')
    pg_depoimentos = bloco(r'<section id="depoimentos".*?</section>')
    pg_duvidas = re.sub(r'\s*<div class="art arch faq-photo">.*?</div>', "", bloco(r'<section id="duvidas".*?</section>'), flags=re.S)
    acompanhamento = """  <section class="hero" aria-labelledby="acomp-title">
    <div class="wrap">
      <div class="hero-text">
        <p class="eyebrow">Acompanhamento nutricional</p>
        <h1 id="acomp-title">Um acompanhamento feito para <em>a tua história</em>.</h1>
        <p class="lead">Nutrição individualizada e baseada em evidência, presencial em Porto Alegre ou online. Com tempo de consulta, leitura atenta dos teus exames e um plano que cabe na tua rotina.</p>
        <div class="hero-actions">
          <a class="btn" href="{zap}" target="_blank" rel="noopener">Agendar pelo WhatsApp <span class="arrow" aria-hidden="true">&rarr;</span></a>
          <a class="btn ghost" href="#planos">Conhecer os planos</a>
        </div>
        <div class="facts" aria-label="Informações rápidas">
          <span class="chip">CRN 15651</span>
          <span class="chip">Presencial e online</span>
          <span class="chip">Atendimento clínico desde 2019</span>
        </div>
      </div>
      <div class="collage">
        <div class="art arch"><img src="/img/torrada.jpg" alt="Café da manhã com torrada, frutas e queijo sobre uma bancada clara, ao lado de uma caneca de vidro" style="object-position:50% 50%"></div>
        <div class="art round"><img src="/img/frutas.jpg" alt="Tigela com morangos, melão e banana" style="object-position:50% 45%"></div>
      </div>
    </div>
  </section>

  <section class="band alt" aria-labelledby="acomp-areas-title">
    <div class="wrap">
      <div class="band-head center">
        <p class="eyebrow">Para quem é</p>
        <h2 id="acomp-areas-title">Onde a nutrição <em>faz diferença</em></h2>
        <p class="lead">Acompanho mulheres, homens e casais em diferentes fases da vida. Se o teu objetivo não estiver aqui, na primeira consulta a gente define juntos o melhor caminho.</p>
      </div>
      {areas}
    </div>
  </section>

  <section class="band" aria-labelledby="acomp-como-title">
    <div class="wrap">
      <div class="process">
        <div class="process-media">
          <div class="art soft"><img src="/img/gestante-cozinha.jpg" alt="Mulher preparando legumes e frutas na bancada de uma cozinha clara" style="object-position:50% 40%"></div>
        </div>
        <div>
          <div class="band-head">
            <p class="eyebrow">Como funciona</p>
            <h2 id="acomp-como-title">Do primeiro contato às <em>consultas seguintes</em></h2>
          </div>
          {etapas}
          {incluido}
          {formatos}
        </div>
      </div>
    </div>
  </section>

  <section class="band alt" aria-label="Planos de acompanhamento">
    <div class="wrap">
      {planos}
      {notas}
    </div>
  </section>

{depoimentos}

{duvidas}
""".format(zap=zap_acomp, areas=pg_areas, etapas=pg_etapas, incluido=pg_incluido, formatos=pg_formatos,
           planos=pg_planos, notas=pg_notas, depoimentos=pg_depoimentos, duvidas=pg_duvidas)
    acompanhamento = acompanhamento.replace(zap, zap_acomp)
    og_acomp = imagem_og("acompanhamento", "torrada.jpg", "50% 50%") + (
        "Café da manhã com torrada e frutas sobre uma bancada clara",)
    servico_acomp = {"@context": "https://schema.org", "@type": "Service", "name": "Acompanhamento nutricional",
                     "description": "Acompanhamento nutricional individualizado, presencial em Porto Alegre e online, com planos de 3 e 5 consultas e plano em dupla.",
                     "url": SITE + "/acompanhamento", "provider": {"@id": SITE + "/#negocio"},
                     "areaServed": [{"@type": "City", "name": "Porto Alegre"}, {"@type": "Country", "name": "Brasil"}]}
    pagina("/acompanhamento", "Acompanhamento nutricional em Porto Alegre e online | Marina Vaucher",
           "Acompanhamento nutricional individualizado com a nutricionista Marina Vaucher (CRN 15651): fertilidade, gestação, saúde da mulher, saúde metabólica e composição corporal. Presencial em Porto Alegre e online.",
           acompanhamento, og_acomp, ld=[servico_acomp, migalhas(("Início", "/"), ("Acompanhamento nutricional", "/acompanhamento"))],
           prioritarias=2)

    # Guia de final de ano: página de venda do e-book (Kiwify), fora do menu
    guia_receitas = [
        ("Entradas e saladas", "Salada tropical · Tabule de quinoa com romã e hortelã · Salada de lentilha com cenoura assada · Bruschetta de Natal · Pastinha de ricota com melado e alecrim · Antepasto de berinjela · Bolinho de bacalhau"),
        ("Pratos principais", "Peru ao molho de laranja · Bacalhau com batatas e brócolis"),
        ("Acompanhamentos", "Arroz natalino · Farofa natalina · Salpicão"),
        ("Sobremesas", "Mousse de maracujá sem açúcar · Rabanada · Bolo de panetone · Torta de maçã · Pavê de morango · Pêssegos grelhados com iogurte e castanhas"),
        ("Bebidas sem álcool", "Drink de uva verde com limão-siciliano · Drink de abacaxi com hortelã · Drink de limão-siciliano e maracujá · Sangria sem álcool"),
    ]
    guia = """  <section class="hero" aria-labelledby="guia-title">
    <div class="wrap">
      <div class="hero-text">
        <p class="eyebrow">E-book · Guia de final de ano</p>
        <h1 id="guia-title">Festas com <em>equilíbrio</em></h1>
        <p class="lead">Orientações práticas e 22 receitas mais leves para aproveitares o Natal e o Ano-Novo com sabor, leveza e sem culpa.</p>
        <div class="facts"><span class="chip">PDF · 34 páginas</span><span class="chip">22 receitas</span><span class="chip">Acesso imediato</span></div>
        <div class="hero-actions"><a class="btn" href="{checkout}">Quero o meu guia · {preco} <span class="arrow" aria-hidden="true">&rarr;</span></a></div>
      </div>
      <div class="art soft" style="aspect-ratio:909/1287;max-width:380px;width:100%;margin-inline:auto;border-radius:6px;box-shadow:0 30px 60px -30px rgba(174,102,71,.45)"><img src="/img/guia-final-capa.jpg" alt="Capa do e-book Festas com Equilíbrio: Papai Noel sentado numa poltrona, com uma fatia de panetone e uma taça de frutas"></div>
    </div>
  </section>

  <section class="band alt" aria-labelledby="guia-dentro-title">
    <div class="wrap">
      <div class="band-head center">
        <p class="eyebrow">O que tem dentro</p>
        <h2 id="guia-dentro-title">Mais do que um livro de <em>receitas</em></h2>
        <p class="lead">Orientações com base científica, explicadas de forma simples, para entenderes o que fazer e por quê.</p>
      </div>
      <div class="priorities six">
        <div class="prio"><strong>Prato de festa equilibrado</strong><p>Proporções simples para montar o prato e por que a ordem dos alimentos faz diferença na saciedade e na glicemia.</p></div>
        <div class="prio"><strong>Água e álcool</strong><p>Hidratação no calor do verão e estratégias para o álcool, com orientações para gestantes, lactantes e casais tentantes.</p></div>
        <div class="prio"><strong>Segurança dos alimentos</strong><p>Como servir, guardar e reaquecer a comida da ceia para que a festa não termine em mal-estar.</p></div>
        <div class="prio"><strong>Por que a balança sobe</strong><p>O que é água, o que é glicogênio e por que o peso a mais depois das festas não significa ganho de gordura.</p></div>
        <div class="prio"><strong>De volta à rotina</strong><p>Um checklist para retomar a alimentação sem loucuras, sem detox e sem compensações.</p></div>
        <div class="prio"><strong>22 receitas</strong><p>Da entrada ao brinde, com rendimento, tempo de preparo e uma dica da nutricionista em cada uma.</p></div>
      </div>
    </div>
  </section>

  <section class="band" aria-labelledby="guia-paginas-title">
    <div class="wrap">
      <div class="band-head center">
        <p class="eyebrow">Por dentro do guia</p>
        <h2 id="guia-paginas-title">Bonito de ler, <em>fácil de usar</em></h2>
      </div>
      <div class="plans" style="margin-top:0;align-items:start">
        <figure class="inline-photo"><img src="/img/guia-final-pag-prato.jpg" alt="Página do guia que mostra como montar o prato de festa, com um prato dividido em metade saladas, um quarto proteínas e um quarto acompanhamentos" style="aspect-ratio:auto;border-radius:4px;box-shadow:0 18px 40px -24px rgba(90,55,35,.45)"><figcaption>Monte o teu prato de festa</figcaption></figure>
        <figure class="inline-photo"><img src="/img/guia-final-pag-receita.jpg" alt="Página de receita do guia: peru ao molho de laranja, com ingredientes, modo de preparo e dica da nutri" style="aspect-ratio:auto;border-radius:4px;box-shadow:0 18px 40px -24px rgba(90,55,35,.45)"><figcaption>Receitas com passo a passo e dica da nutri</figcaption></figure>
        <figure class="inline-photo"><img src="/img/guia-final-pag-dicas.jpg" alt="Página do guia com seis dicas para curtir as festas" style="aspect-ratio:auto;border-radius:4px;box-shadow:0 18px 40px -24px rgba(90,55,35,.45)"><figcaption>6 dicas para lembrar</figcaption></figure>
      </div>
    </div>
  </section>

  <section class="band alt" aria-labelledby="guia-receitas-title">
    <div class="wrap">
      <div class="band-head center">
        <p class="eyebrow">As receitas</p>
        <h2 id="guia-receitas-title">Da entrada ao <em>brinde</em></h2>
        <p class="lead">Versões mais leves e nutritivas dos clássicos de fim de ano, e algumas novidades.</p>
      </div>
      <div class="priorities six">
{receitas}
      </div>
    </div>
  </section>

  <section class="band" aria-labelledby="guia-quem-title">
    <div class="wrap about">
      <div class="about-text">
        <p class="eyebrow">Para quem é</p>
        <h2 id="guia-quem-title">Para celebrar sem abrir <em>mão de nada</em></h2>
        <ul class="checklist" style="display:grid;gap:14px;margin:0">
          <li>Para quem quer aproveitar as festas sem culpa e sem exageros.</li>
          <li>Para quem vai receber em casa e procura opções mais leves para a ceia.</li>
          <li>Para gestantes, lactantes e casais tentantes que querem orientações seguras para este período.</li>
          <li>Para quem quer opções sem álcool para brindar.</li>
        </ul>
      </div>
      <div class="about-text">
        <p class="quote">“O que define os teus resultados é aquilo que fazes na maior parte do tempo. As ceias de Natal e de Ano-Novo são exceções, e está tudo bem que sejam.”</p>
        <p class="lead">Marina Vaucher, nutricionista · CRN 15651</p>
      </div>
    </div>
  </section>

  <section class="band alt" id="comprar" aria-labelledby="guia-comprar-title">
    <div class="wrap">
      <div class="plan featured" style="max-width:560px;margin-inline:auto;text-align:center;justify-items:center;gap:14px">
        <p class="kicker">E-book em PDF</p>
        <h2 id="guia-comprar-title" style="color:var(--on-accent)">Festas com <em style="color:var(--on-accent)">equilíbrio</em></h2>
        <ul class="perks" style="width:100%;text-align:left">
          <li>Orientações para durante e depois das festas</li>
          <li>22 receitas, incluindo 4 drinks sem álcool</li>
          <li>34 páginas para ler no celular, no computador ou imprimir</li>
          <li>Acesso imediato após a confirmação do pagamento</li>
        </ul>
        <h3 style="font-style:normal;font-size:2.6rem;margin-top:6px">{preco}</h3>
        <p>Pagamento único por Pix ou cartão</p>
        <a class="btn light" href="{checkout}">Quero o meu guia <span class="arrow" aria-hidden="true">&rarr;</span></a>
        <p style="font-size:0.8rem">Compra processada com segurança pela Kiwify.</p>
      </div>
    </div>
  </section>

  <section class="band" aria-labelledby="guia-duvidas-title">
    <div class="wrap faq-grid">
      <div class="band-head">
        <p class="eyebrow">Dúvidas</p>
        <h2 id="guia-duvidas-title">Perguntas <em>frequentes</em></h2>
      </div>
      <div class="faq">
        <details><summary>Como recebo o e-book?</summary><p>Assim que o pagamento é confirmado, recebes por e-mail o acesso à área de membros da Kiwify, onde o PDF fica disponível para download. No Pix, a liberação costuma ser imediata.</p></details>
        <details><summary>Consigo ler no celular? Posso imprimir?</summary><p>Sim. O guia é um PDF em formato A4, que podes ler no celular, no tablet ou no computador, e também imprimir.</p></details>
        <details><summary>As orientações servem para gestantes e tentantes?</summary><p>O guia traz cuidados específicos para gestantes, lactantes e casais tentantes, como o álcool e a segurança dos alimentos. Ainda assim, são orientações gerais: segue sempre as recomendações do teu plano alimentar.</p></details>
        <details><summary>O guia substitui uma consulta?</summary><p>Não. O material traz orientações gerais e não substitui o acompanhamento nutricional individualizado.</p></details>
        <details><summary>Quais são as formas de pagamento?</summary><p>Pix e cartão de crédito, pelo checkout seguro da Kiwify.</p></details>
      </div>
    </div>
  </section>
""".format(checkout=esc(GUIA_CHECKOUT), preco=GUIA_PRECO, receitas="\n".join(
        '        <div class="prio"><strong>%s</strong><p>%s</p></div>' % (c, r) for c, r in guia_receitas))
    og_guia = imagem_og("guia-de-final-de-ano", "guia-final-og.jpg", "50% 50%") + (
        "Capa do e-book Festas com Equilíbrio, guia de final de ano da nutricionista Marina Vaucher",)
    produto_guia = {"@context": "https://schema.org", "@type": "Product", "name": "Festas com Equilíbrio: Guia de Final de Ano",
                    "description": "E-book com orientações e 22 receitas mais leves para o Natal e o Ano-Novo.",
                    "image": og_guia[0], "brand": {"@type": "Brand", "name": "Marina Vaucher Nutricionista"},
                    "offers": {"@type": "Offer", "price": GUIA_PRECO.replace("R$", "").strip().replace(",", "."),
                               "priceCurrency": "BRL", "availability": "https://schema.org/InStock", "url": SITE + "/guia-de-final-de-ano"}}
    pagina("/guia-de-final-de-ano", "Festas com Equilíbrio: guia de final de ano | Marina Vaucher, nutricionista",
           "E-book da nutricionista Marina Vaucher com orientações e 22 receitas mais leves para aproveitar o Natal e o Ano-Novo com equilíbrio e sem culpa.",
           guia, og_guia, ld=[produto_guia, migalhas(("Início", "/"), ("Guia de final de ano", "/guia-de-final-de-ano"))],
           tipo="product", prioritarias=1)

    # 404
    nao_encontrada ="""  <section class="band notfound" aria-labelledby="erro-title">
    <div class="wrap">
      <div class="band-head center">
        <p class="eyebrow">Erro 404</p>
        <h1 id="erro-title">Página não <em>encontrada</em></h1>
        <p class="lead">O endereço que procuraste não existe ou mudou de lugar. Os artigos do blog agora têm endereços próprios.</p>
        <div class="hero-actions"><a class="btn" href="/">Ir para o início</a><a class="btn ghost" href="/blog/">Ver o blog</a></div>
      </div>
    </div>
  </section>
"""
    # Pré-consulta: formulários para novos pacientes (fora do menu, mas pode aparecer no Google)
    pre_consulta = """  <section class="band" aria-labelledby="pre-title">
    <div class="wrap">
      <div class="band-head center">
        <p class="eyebrow">Novos pacientes</p>
        <h1 id="pre-title">Formulário de <em>pré-consulta</em></h1>
        <p class="lead">Antes da primeira consulta, preenche o formulário que combina contigo. Com as tuas respostas, eu chego à consulta já conhecendo a tua história, e o nosso tempo juntos rende mais.</p>
      </div>
      <div class="notes3 notes2">
        <div><h3>Primeira consulta</h3><p>Para quem não está grávida, com qualquer objetivo, inclusive tentantes e casais.</p><a class="btn" href="https://bit.ly/primeiraconsultaMV" target="_blank" rel="noopener">Preencher formulário de primeira consulta</a></div>
        <div><h3>Gestantes</h3><p>Se estás grávida, este é o teu formulário.</p><a class="btn" href="https://bit.ly/consultagestante" target="_blank" rel="noopener">Preencher formulário de gestante</a></div>
      </div>
    </div>
  </section>
"""
    pagina("/preconsulta", "Pré-consulta | " + NOME,
           "Formulários de pré-consulta para novos pacientes da nutricionista Marina Vaucher, em Porto Alegre e online.",
           pre_consulta, og_inicio)

    # Consulta online: página oculta (sem link no site, fora do sitemap, noindex) que leva ao Google Meet
    MEET = "https://meet.google.com/obu-qgec-cki"
    consulta_online = """  <section class="band notfound" aria-labelledby="online-title">
    <div class="wrap">
      <div class="band-head center">
        <p class="eyebrow">Consulta online</p>
        <h1 id="online-title">Abrindo a <em>sala da consulta</em>…</h1>
        <p class="lead">Se o Google Meet não abrir sozinho em alguns segundos, clica no botão abaixo.</p>
        <div class="hero-actions"><a class="btn" href="%s">Entrar na consulta</a></div>
      </div>
    </div>
  </section>
""" % MEET
    pagina("/consultaonline", "Consulta online | " + NOME, "Sala da consulta online.",
           consulta_online, og_inicio, indexar=False,
           extra_head='<meta name="referrer" content="no-referrer">\n<meta http-equiv="refresh" content="0; url=%s">\n'
                      '<script>location.replace("%s")</script>' % (MEET, MEET))

    pagina("/404", "Página não encontrada | " + NOME, "Esta página não existe ou mudou de endereço.",
           nao_encontrada, og_inicio, indexar=False)

    # sitemap.xml e robots.txt
    linhas = "\n".join("  <url><loc>%s</loc><lastmod>%s</lastmod></url>" % u for u in MAPA)
    gravar("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n%s\n</urlset>\n' % linhas)
    gravar("robots.txt", "User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % SITE)
    # llms.txt: resumo do site em texto simples para assistentes de IA (formato proposto em llmstxt.org)
    linhas_blog = "\n".join("- [%s](%s/blog/%s): %s" % (sem_tags(p["titulo"]), SITE, p["slug"], p.get("descricao") or p["resumo"])
                             for p in posts)
    linhas_areas = "\n".join("- [%s](%s/areas/%s): %s" % (sem_tags(a["titulo"]), SITE, a["slug"], a["descricao"]) for a in areas)
    gravar("llms.txt", """# Marina Vaucher, nutricionista em Porto Alegre

> Marina Vaucher é nutricionista (CRN 15651) com atendimento presencial em Porto Alegre (Trend Corporate, Av. Mariland, 777)
> e online para todo o Brasil e o exterior. Atua em fertilidade feminina e masculina, preparo para FIV, gestação, SOP,
> endometriose, climatério, emagrecimento, composição corporal e saúde metabólica, com conduta baseada em evidência.
> Membro da Sociedade Brasileira de Reprodução Humana (SBRH). Atendimento clínico desde 2019.

- Agendamento: WhatsApp +55 51 99944-4797 (https://wa.me/5551999444797)
- E-mail: {email}
- Instagram: https://instagram.com/marinavaucher

## Áreas de atuação

{areas}

## Artigos do blog

{blog}

## Páginas

- [Início]({site}/): apresentação, como funciona o atendimento, planos de acompanhamento e perguntas frequentes
- [Blog]({site}/blog/): todos os artigos
- [Pré-consulta]({site}/preconsulta): formulários para novos pacientes
""".format(email=negocio.get("email", ""), areas=linhas_areas, blog=linhas_blog, site=SITE))
    # Cabeçalhos de cache do Netlify (vale também para publicação por upload manual)
    gravar("_headers", "/assets/*\n  Cache-Control: public, max-age=31536000, immutable\n\n/img/*\n  Cache-Control: public, max-age=604800\n")
    # GitHub Pages: domínio próprio e publicação dos arquivos como estão
    gravar("CNAME", "marinavaucher.com.br\n")
    gravar(".nojekyll", "")
    print("Site gerado em site/: %d páginas no sitemap." % len(MAPA))


def servir(porta=8000):
    """Servidor local que imita o Netlify: /blog/x serve blog/x.html e erros mostram 404.html."""
    import functools
    import http.server

    class Handler(http.server.SimpleHTTPRequestHandler):
        def send_head(self):
            caminho = self.path.split("?")[0].split("#")[0]
            alvo = OUT / caminho.lstrip("/")
            if not caminho.endswith("/") and not alvo.exists() and alvo.with_suffix(".html").exists():
                self.path = caminho + ".html"
            return super().send_head()

        def send_error(self, code, message=None, explain=None):
            if code == 404:
                corpo = (OUT / "404.html").read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
            else:
                super().send_error(code, message, explain)

    handler = functools.partial(Handler, directory=str(OUT))
    print("Servindo em http://localhost:%d (Ctrl+C para parar)" % porta)
    http.server.ThreadingHTTPServer(("127.0.0.1", porta), handler).serve_forever()


if __name__ == "__main__":
    construir()
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        servir()
