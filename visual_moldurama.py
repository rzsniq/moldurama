from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageTk


# A posição do recorte diferencia as fotos de retrato das paisagens.
ELEMENTOS = {
    "Padrão": ("linhas", (0.50, 0.50)),
    "Windows XP": ("paisagem", (0.50, 0.54)),
    "Futurista": ("circuitos", (0.50, 0.50)),
    "Super Irmã Dora": ("raios", (0.45, 0.26)),
    "Irmã Dora": ("pontilhado", (0.50, 0.22)),
    "Galo Cego": ("trama", (0.50, 0.26)),
    "Lula": ("arquivo", (0.49, 0.23)),
    "Mito": ("faixas", (0.50, 0.23)),
    "Siqueira Jr.": ("estudio", (0.57, 0.20)),
}


def criar_estilo_xp(estilo, janela):
    """Elementos de interface com relevo e cores da edição azul do tema."""
    tema_anterior = estilo.theme_use()
    estilo.theme_create("moldurama-xp", parent="clam")
    estilo.theme_use("moldurama-xp")
    imagens = []

    def esmalte(tamanho, topo, base, borda, luz, raio=3):
        degradê = ImageOps.colorize(Image.linear_gradient("L"), topo, base).resize(tamanho)
        mascara = Image.new("L", tamanho)
        l, a = tamanho
        ImageDraw.Draw(mascara).rounded_rectangle((0, 0, l - 1, a - 1), radius=raio, fill=255)
        degradê.putalpha(mascara)
        d = ImageDraw.Draw(degradê)
        d.rounded_rectangle((0, 0, l - 1, a - 1), radius=raio, outline=borda)
        d.line((raio, 1, l - raio - 1, 1), fill=luz)
        imagem = ImageTk.PhotoImage(degradê, master=janela)
        imagens.append(imagem)
        return imagem

    comum = esmalte((22, 24), "#FFFFFF", "#DCD9C8", "#6784AB", "#FFFFFF")
    ativo = esmalte((22, 24), "#FFFFFF", "#E5EDF8", "#3A66A9", "#FFF4BF")
    foco = esmalte((22, 24), "#FCFEFF", "#D9E9FF", "#285CB4", "#FFFFFF")
    pressionado = esmalte((22, 24), "#C8D7EE", "#F6F8FC", "#3F608E", "#ACC8EE")
    inativo = esmalte((22, 24), "#F5F3EB", "#E9E6D8", "#ACADAB", "#FFFFFF")
    verde = esmalte((22, 24), "#388845", "#20632D", "#1D5630", "#82BB77")
    verde_ativo = esmalte((22, 24), "#489950", "#246932", "#174C26", "#AADE92")
    verde_pressionado = esmalte((22, 24), "#246932", "#388845", "#154222", "#63AC63")
    trilho = esmalte((22, 14), "#E2E0D5", "#FFFFFF", "#8B96A0", "#C9CBD0", raio=2)
    barra = esmalte((13, 11), "#80CB44", "#319128", "#327632", "#BDEB85", raio=2)

    estilo.element_create("XP.Botao", "image", comum,
                          ("disabled", inativo), ("pressed", pressionado),
                          ("active", ativo), ("focus", foco), border=(4, 4, 4, 4), sticky="nswe")
    estilo.element_create("XP.Iniciar", "image", verde,
                          ("disabled", inativo), ("pressed", verde_pressionado),
                          ("active", verde_ativo), ("focus", verde_ativo),
                          border=(4, 4, 4, 4), sticky="nswe")
    estilo.element_create("XP.Trilho", "image", trilho, border=3, sticky="nswe")
    estilo.element_create("XP.pbar", "image", barra, border=2, sticky="nswe")
    for estilo_botao, elemento in (("TButton", "XP.Botao"), ("Destaque.TButton", "XP.Iniciar")):
        estilo.layout(estilo_botao, [(elemento, {"sticky": "nswe", "children": [
            ("Button.focus", {"sticky": "nswe", "children": [
                ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})
            ]})
        ]})])
    estilo.layout("Horizontal.TProgressbar", [("XP.Trilho", {"sticky": "nswe", "children": [
        ("XP.pbar", {"side": "left", "sticky": "ns"})
    ]})])
    estilo.theme_use(tema_anterior)
    return imagens


def _grafismos(tipo, imagem, destaque, *, log):
    """Desenha elementos próprios de cada tema sobre uma camada transparente."""
    l, a = imagem.size
    camada = Image.new("RGBA", imagem.size)
    d = ImageDraw.Draw(camada)
    rgb = tuple(bytes.fromhex(destaque.lstrip("#")))
    cor = (*rgb, 36 if log else 92)
    suave = (*rgb, 19 if log else 44)
    esquerda = l * 2 // 5 if log else 0

    if tipo == "circuitos":
        for x in range(esquerda, l, 31):
            d.line((x, 0, x, a), fill=suave)
        for y in range(14, a, 34):
            d.line((esquerda, y, esquerda + 54, y, esquerda + 83, y + 17,
                    esquerda + 215, y + 17), fill=cor, width=2)
            d.ellipse((esquerda + 211, y + 13, esquerda + 219, y + 21), fill=cor)
    elif tipo == "raios":
        centro = (esquerda + 57, a * 2 // 5)
        for y in range(-a // 2, a * 2, 36):
            d.line((centro, (l, y)), fill=cor, width=2)
        for raio in (42, 76, 112):
            x, y = centro
            d.ellipse((x - raio, y - raio, x + raio, y + raio), outline=suave, width=2)
    elif tipo == "pontilhado":
        for y in range(10, a, 17):
            for x in range(esquerda + y % 34, l, 29):
                r = 2 + x % 3
                d.ellipse((x, y, x + r * 2, y + r * 2), fill=cor)
    elif tipo == "trama":
        for x in range(esquerda - a, l, 18):
            d.line((x, a, x + a, 0), fill=suave, width=2)
        for x in range(esquerda, l + a, 27):
            d.line((x, a, x - a, 0), fill=cor)
    elif tipo == "arquivo":
        for y in range(12, a, 18):
            d.line((esquerda, y, l, y), fill=suave)
        for x in range(esquerda + 8, l, 68):
            d.line((x, 0, x, a), fill=suave)
            for y in range(14, a, 36):
                d.line((x, y, x + 12, y), fill=cor, width=2)
    elif tipo == "faixas":
        for x in range(esquerda - a, l, 88):
            d.polygon(((x, a), (x + a, 0), (x + a + 22, 0), (x + 22, a)),
                      fill=(242, 199, 70, 24 if log else 69))
    elif tipo == "estudio":
        for x in (esquerda + 44, esquerda + 105, esquerda + 180):
            d.polygon(((x, 0), (x + 28, 0), (x + a, a), (x + a - 114, a)), fill=suave)
        for y in range(16, a, 39):
            d.line((esquerda, y, esquerda + 88, y), fill=cor, width=2)
    else:
        for y in (11, a - 12):
            d.line((esquerda + 12, y, l - 12, y), fill=suave)
        if not log:
            d.line((12, 11, 101, 11), fill=cor, width=3)
    return Image.alpha_composite(imagem.convert("RGBA"), camada).convert("RGB")


def renderizar_tema(nome, cores, foto, tamanho, *, log=False):
    tipo, ancora = ELEMENTOS[nome]
    fundo, painel, _, _, campo, destaque, _ = cores
    l, a = tamanho
    claro = campo if log else fundo
    if tipo == "paisagem" and foto is not None:
        paisagem = ImageOps.fit(foto, tamanho, centering=ancora)
        return Image.blend(Image.new("RGB", tamanho, campo), paisagem, 0.25) if log else paisagem

    degradê = Image.linear_gradient("L").rotate(90).resize(tamanho, Image.Resampling.BILINEAR)
    base = ImageOps.colorize(degradê, painel, claro)
    if log:
        base = Image.blend(Image.new("RGB", tamanho, campo), base, 0.26)
    if foto is not None:
        capa = ImageOps.fit(foto, tamanho, centering=ancora)
        if tipo == "arquivo":
            capa = ImageOps.grayscale(capa).convert("RGB")
        if log:
            faixa = degradê.point(lambda v: 12 + v * 35 // 255)
            base.paste(capa, (0, 0), faixa)
        else:
            base = Image.blend(base, capa.filter(ImageFilter.GaussianBlur(13)), 0.28)
    base = _grafismos(tipo, base, destaque, log=log)
    if foto is None or log:
        return base

    largura = min(l, 263 if tipo == "raios" else 253)
    altura = min(a, round(largura * foto.height / foto.width))
    retrato = ImageOps.fit(foto, (largura, altura), centering=ancora)
    mascara = Image.linear_gradient("L").rotate(90).resize(retrato.size)
    mascara = ImageOps.invert(mascara).point(lambda v: min(255, round(v * largura / 54)))
    vertical = Image.new("L", (1, altura))
    vertical.putdata([round(255 * min(1, (y + 1) / 16, (altura - y) / 26))
                      for y in range(altura)])
    mascara = ImageChops.multiply(mascara, vertical.resize(retrato.size))
    base.paste(retrato, (0, (a - altura) // 2), mascara)
    return base
