import os, re
from pathlib import Path
from flask import Flask, render_template, request, send_file, jsonify
from gerar_pdf import gerar_pdf

BASE_DIR = Path(__file__).resolve().parent

app = Flask(
    __name__,
    static_folder=str(BASE_DIR / "static"),
    template_folder=str(BASE_DIR / "templates"),
)

@app.get("/")
def index():
    return render_template("index.html")

def _pegar_dados():
    """Lê payload via form ou JSON e normaliza campos esperados."""
    data = request.get_json(silent=True) or request.form.to_dict(flat=True) or {}
    campos = [
        "cliente", "localidade", "potencia_sistema", "consultor",
        "geracao_estimada", "quantidade_placas", "qtd_inversor",
        "marca_inversor", "potencia_inversor", "valor_total", "modelo_pdf"
    ]
    return {k: (data.get(k) or "").strip() for k in campos}

@app.post("/gerar")
def gerar():
    try:
        dados = _pegar_dados()
        if not dados["cliente"]:
            return jsonify({"error": "campo 'cliente' é obrigatório"}), 400

        # gerar_pdf já retorna o caminho absoluto (ex.: /tmp/Proposta_X.pdf)
        pdf_path = gerar_pdf(dados, debug=False)

        # nome de arquivo seguro para download
        nome_seguro = re.sub(r'[\\/:*?"<>|]+', "_", dados["cliente"])
        filename = f"Proposta {nome_seguro}.pdf"

        return send_file(
            pdf_path,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename,
        )

    except FileNotFoundError as e:
        # normalmente: faltou o template no deploy
        app.logger.exception("Template PDF não encontrado")
        return jsonify({"error": "Template PDF não encontrado no servidor", "detail": str(e)}), 500
    except Exception as e:
        app.logger.exception("Erro ao gerar PDF")
        return jsonify({"error": "Falha ao gerar PDF", "detail": str(e)}), 500

@app.get("/health")
def health():
    return {"ok": True}

if __name__ == "__main__":
    # útil para rodar local ou como plano B no Render (Start Command: python -u app.py)
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
