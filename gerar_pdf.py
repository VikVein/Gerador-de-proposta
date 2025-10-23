from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import cm
from reportlab.lib.colors import HexColor
from PyPDF2 import PdfReader, PdfWriter
from io import BytesIO
from decimal import Decimal, ROUND_HALF_UP
import os, json, re

def gerar_pdf(dados, debug=False):
    """
    Gera o PDF final usando um template base.
    - Encontra arquivos via caminhos ABSOLUTOS (robusto p/ Render).
    - Salva em /tmp e retorna o caminho final.
    """
    # ==== paths/base ====
    BASE_DIR = Path(__file__).resolve().parent
    OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/tmp"))
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # permitir escolher modelo via dados["modelo_pdf"] ou default
    modelo_nome = (dados.get("modelo_pdf") or "proposta_principal.pdf").strip()

    # helpers para achar arquivos
    def achar(arquivo, extras=()):
        candidatos = [
            BASE_DIR / arquivo,
            BASE_DIR / "pdf" / "modelos" / arquivo,
            BASE_DIR / "static" / arquivo,
            *(Path(p) / arquivo for p in extras),
        ]
        for p in candidatos:
            if p.exists():
                return p
        return None

    pdf_base_path = achar(modelo_nome)
    if not pdf_base_path:
        raise FileNotFoundError(
            f"Template PDF '{modelo_nome}' não encontrado. "
            f"Tente colocar em: {BASE_DIR}/, {BASE_DIR/'pdf/modelos'}/ ou {BASE_DIR/'static'}/"
        )

    mapa_path = achar("mapa_campos.json", extras=[BASE_DIR / "pdf" / "mapas"])
    # mapa_campos é opcional; se não achar, segue com {}:
    mapa_campos = {}
    if mapa_path:
        try:
            mapa_campos = json.loads(mapa_path.read_text(encoding="utf-8"))
        except Exception:
            mapa_campos = {}

    # ==== nome de saída (sanitizado) ====
    cliente = (dados.get("cliente") or "Cliente").strip()
    cliente_seguro = re.sub(r'[\\/:*?"<>|]+', "_", cliente)
    nome_saida = f"Proposta_{cliente_seguro}{'_DEBUG' if debug else ''}.pdf"
    caminho_saida = OUTPUT_DIR / nome_saida

    # ==== canvas base ====
    packet = BytesIO()
    c = canvas.Canvas(packet, pagesize=A4)
    width, height = A4
    height_cm = height / cm

    # ==== fontes (Montserrat se existir em static/fonts) ====
    fonte_titulo = "Helvetica-Bold"
    fonte_texto = "Helvetica"
    try:
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfbase import pdfmetrics
        fonts_dir = BASE_DIR / "static" / "fonts"
        semibold = fonts_dir / "Montserrat-SemiBold.ttf"
        regular = fonts_dir / "Montserrat-Regular.ttf"
        if semibold.exists():
            pdfmetrics.registerFont(TTFont("Montserrat-SemiBold", str(semibold)))
            fonte_titulo = "Montserrat-SemiBold"
        if regular.exists():
            pdfmetrics.registerFont(TTFont("Montserrat-Regular", str(regular)))
            fonte_texto = "Montserrat-Regular"
    except Exception as exc:
        print(f"⚠️  Falha ao registrar Montserrat ({exc}). Usando Helvetica.")

    # ==== helpers moeda ====
    def quantizar_brl(valor):
        return valor.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    def formatar_brl(valor):
        vq = quantizar_brl(valor)
        inteira, dec = f"{vq:.2f}".split(".")
        inteira_fmt = f"{int(inteira):,}".replace(",", ".")
        return f"{inteira_fmt},{dec}"

    # ==== valores numéricos (total e parcela) ====
    valor_total_bruto = (dados.get('valor_total') or '').strip()
    somente_digitos = ''.join(ch for ch in valor_total_bruto if ch.isdigit())
    valor_total_decimal = Decimal(somente_digitos) / Decimal('100') if somente_digitos else None
    parcela_18x_decimal = (valor_total_decimal / Decimal('18') * Decimal('1.16')) if valor_total_decimal else None

    # ==== textos página 1 ====
    c.setFont(fonte_titulo, 30.2)
    c.setFillColorRGB(40/255, 168/255, 228/255)
    c.drawString(1.2*cm, (height_cm - 15.8)*cm, f"{cliente}")

    localidade_raw = (dados.get('localidade') or '').strip()
    if localidade_raw:
        partes = [p.strip() for p in localidade_raw.replace('/', '-').split('-') if p.strip()]
        if len(partes) >= 2:
            cidade = '-'.join(partes[:-1]).strip()
            estado = partes[-1][:2].upper()
            localidade_formatada = f"{cidade} - {estado}"
        else:
            localidade_formatada = partes[0]
    else:
        localidade_formatada = ''
    c.drawString(1.2*cm, (height_cm - 18.8)*cm, localidade_formatada)

    potencia = (dados.get('potencia_sistema') or '').strip()
    if potencia and not potencia.upper().endswith("KWP"):
        potencia_texto = f"{potencia} KWp"
    else:
        potencia_texto = potencia
    c.drawString(1.2*cm, (height_cm - 21.8)*cm, potencia_texto)

    c.drawString(1.2*cm, (height_cm - 24.7)*cm, f"{dados.get('consultor','')}")

    c.save()
    packet.seek(0)
    overlay = PdfReader(packet)

    # ==== overlay de valores (última página) ====
    valor_overlay = None
    if valor_total_decimal is not None:
        vpack = BytesIO()
        vc = canvas.Canvas(vpack, pagesize=A4)
        vc.setFillColorRGB(251/255, 175/255, 63/255)
        valor_texto = f"R$ {formatar_brl(valor_total_decimal)}"
        parcela_texto = f"R$ {formatar_brl(parcela_18x_decimal)}" if parcela_18x_decimal else ""
        vc.setFont(fonte_titulo, 35.5)
        vc.drawCentredString(width/3.48, 14.6*cm, valor_texto)
        if parcela_texto:
            vc.setFont(fonte_titulo, 22.1)
            vc.drawCentredString(width/1.87, 13.77*cm, parcela_texto)
        vc.save()
        vpack.seek(0)
        valor_overlay = PdfReader(vpack)

    # ==== textos página 3 (mapa_campos.json) ====
    def pluralizar(numero_str, singular, plural):
        if not numero_str:
            return ""
        try:
            numero = int(float(str(numero_str).replace(',', '.')))
        except ValueError:
            return str(numero_str)
        return f"{numero} {singular if abs(numero)==1 else plural}"

    campos_texto = mapa_campos.get("text", {}) if isinstance(mapa_campos, dict) else {}
    geracao_estimada_texto = (dados.get("geracao_estimada") or "").strip()
    if geracao_estimada_texto:
        base = geracao_estimada_texto
        if "kwh" not in base.lower(): base += " kWh/mês"
        if ("mês" not in base.lower()) and ("mes" not in base.lower()) and ("kwh" in base.lower()): base += " /mês"
        geracao_estimada_texto = base.replace("KWH","kWh").replace("Kwh","kWh").replace("kwh","kWh")

    quantidade_placas = (dados.get("quantidade_placas") or "").strip()
    qtd_inversor = (dados.get("qtd_inversor") or "").strip()
    marca_inversor = (dados.get("marca_inversor") or "").strip()
    potencia_inversor = (dados.get("potencia_inversor") or "").strip()
    if potencia_inversor and not potencia_inversor.lower().endswith("kw"):
        potencia_inversor = f"{potencia_inversor} kW"
    potencia_inversor = potencia_inversor.replace("KW","kW").replace("Kw","kW").replace("kw","kW") if potencia_inversor else ""

    partes_equip = []
    placas_txt = pluralizar(quantidade_placas, "Placa", "Placas") if quantidade_placas else ""
    if placas_txt: partes_equip.append(placas_txt)
    inv_txt = pluralizar(qtd_inversor, "Inversor", "Inversores") if qtd_inversor else ""
    inv_full = " ".join(p for p in [inv_txt, marca_inversor, potencia_inversor] if p).strip()
    if inv_full: partes_equip.append(inv_full)
    equipamentos_texto = " | ".join(partes_equip)

    textos_para_renderizar = {
        "geracao_estimada": geracao_estimada_texto,
        "equipamentos": equipamentos_texto,
    }
    textos_para_renderizar = {k:v for k,v in textos_para_renderizar.items() if v and k in campos_texto}

    texto_overlay = None
    if textos_para_renderizar:
        tpack = BytesIO()
        tc = canvas.Canvas(tpack, pagesize=A4)
        for campo, texto in textos_para_renderizar.items():
            cfg = campos_texto[campo]
            try:
                tc.setFillColor(HexColor("#737373"))
            except Exception:
                tc.setFillColorRGB(0.45, 0.45, 0.45)
            size = cfg.get("size", 14)
            tc.setFont(fonte_texto, size)
            align = (cfg.get("align","left") or "left").lower()
            x = cfg.get("x", 0); y = cfg.get("y", 0)
            if align == "center":
                tc.drawCentredString(x, y, texto)
            elif align == "right":
                tc.drawRightString(x, y, texto)
            else:
                tc.drawString(x, y, texto)
        tc.save()
        tpack.seek(0)
        texto_overlay = PdfReader(tpack)

    # grade debug (página 3)
    grade_overlay = None
    if debug:
        gpack = BytesIO()
        gc = canvas.Canvas(gpack, pagesize=A4)
        passo = 5*cm; subdiv = 10
        gc.setFont("Helvetica", 5)
        for x in range(0, int(width), int(passo/subdiv)):
            if int(x*10/passo) % 10 == 0:
                gc.setStrokeColorRGB(0.6,0.6,0.6); gc.setLineWidth(0.3)
            else:
                gc.setStrokeColorRGB(0.85,0.85,0.85); gc.setLineWidth(0.1)
            gc.line(x,0,x,height); gc.drawString(x+2, height-8, f"{x/cm:.1f}")
        for y in range(0, int(height), int(passo/subdiv)):
            if int(y*10/passo) % 10 == 0:
                gc.setStrokeColorRGB(0.6,0.6,0.6); gc.setLineWidth(0.3)
            else:
                gc.setStrokeColorRGB(0.85,0.85,0.85); gc.setLineWidth(0.1)
            gc.line(0,y,width,y); gc.drawString(2, y+2, f"{y/cm:.1f}")
        gc.save()
        gpack.seek(0)
        grade_overlay = PdfReader(gpack)

    # ==== merge com template ====
    writer = PdfWriter()
    with pdf_base_path.open("rb") as fbase:
        base = PdfReader(fbase)

        for i, page in enumerate(base.pages):
            if i == 0 and len(overlay.pages) > 0:
                page.merge_page(overlay.pages[0])

            # última página
            if valor_overlay and i == (len(base.pages) - 1) and len(valor_overlay.pages) > 0:
                page.merge_page(valor_overlay.pages[0])

            # página 3 (index 2)
            if i == 2 and texto_overlay and len(texto_overlay.pages) > 0:
                page.merge_page(texto_overlay.pages[0])
            if debug and i == 2 and grade_overlay and len(grade_overlay.pages) > 0:
                page.merge_page(grade_overlay.pages[0])

            writer.add_page(page)

    with caminho_saida.open("wb") as fout:
        writer.write(fout)

    print(f"✅ PDF gerado: {caminho_saida}")
    return str(caminho_saida)
