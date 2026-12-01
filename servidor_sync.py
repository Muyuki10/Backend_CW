import json
import os
import subprocess
import sys
import threading
from datetime import datetime

import pandas as pd
from flask import Flask, request, jsonify

from preservar import preservar_textos
from tradutor_samsung import calcular_normal, calcular_z, achar_desvios, limpar, HORAS_MINIMAS

# Servidor do monitoramento contínuo.
# O app CuidaWatch Sync (celular) manda os dados de um dia para /sync.
# O servidor junta esse dia na ficha do Paciente e RECALCULA todos os dias
# com a MESMA regra do tradutor_samsung.py (normal, z, dado completo, alertas).


app = Flask(__name__)
CAMINHO_JSON = "dados_prontos/json/paciente_murilo_fit3.json"
SINAIS = ["bpm_max", "passos", "sono_horas"]
trava = threading.Lock()  # um sync de cada vez: dois ao mesmo tempo estragariam o arquivo


def montar_dia(dados):
    """Transforma o que o celular mandou num dia no formato da ficha."""
    agora_str = datetime.now().strftime("%Y-%m-%dT%H:%M")
    dia_str = dados.get("dia") or datetime.now().strftime("%Y-%m-%d")

    bpm_por_h = {}
    todos_bpms = []
    for item in dados.get("batimentos", []):
        h = int(item["hora"])
        val = float(item["bpm"])
        todos_bpms.append(val)
        bpm_por_h.setdefault(h, []).append(val)

    passos_por_h = {}
    for item in dados.get("passos_por_hora", []):
        h = int(item["hora"])
        passos_por_h[h] = passos_por_h.get(h, 0) + int(item["passos"])

    lista_horas = []
    for h in sorted(set(bpm_por_h) | set(passos_por_h)):
        bpms_h = bpm_por_h.get(h, [])
        lista_horas.append({
            "hora": h,
            "bpm": round(sum(bpms_h) / len(bpms_h), 1) if bpms_h else None,
            "passos": passos_por_h.get(h),
            "simulado": False,
        })

    # Hora do pico = hora com a maior média de batimentos (igual ao tradutor)
    horas_com_bpm = [x for x in lista_horas if x["bpm"] is not None]
    pico = max(horas_com_bpm, key=lambda x: x["bpm"]) if horas_com_bpm else None

    dia = {
        "dia": dia_str,
        "simulado": False,
        "bpm_medio": round(sum(todos_bpms) / len(todos_bpms), 1) if todos_bpms else None,
        "bpm_min": round(min(todos_bpms)) if todos_bpms else None,
        "bpm_max": round(max(todos_bpms)) if todos_bpms else None,
        "passos": sum(passos_por_h.values()) if passos_por_h else None,
        "sono_horas": dados.get("sono_horas"),
        "horas_medidas": len(horas_com_bpm),  # igual ao tradutor: horas com batimento
        "hora_do_pico": pico["hora"] if pico else None,
        "bpm_hora_do_pico": pico["bpm"] if pico else None,
        "passos_na_hora_do_pico": pico["passos"] if pico else None,
        "batimentos_por_hora": lista_horas,
    }
    ultimo_reg = dados.get("ultimo_registro") or agora_str
    return dia, ultimo_reg


def juntar_dia(dias, novo):
    """Coloca o dia novo na ficha. Se o dia já existe, troca pelos dados novos,
    mantendo o valor antigo só onde o celular não mandou nada."""
    existente = next((d for d in dias if d["dia"] == novo["dia"]), None)
    if existente is None:
        dias.append(novo)
        return
    for campo, valor in novo.items():
        if valor is None or valor == []:
            continue
        existente[campo] = valor


def recalcular(dias):
    """Recalcula normal, z, dado completo, desvios e alerta de TODOS os dias,
    com as funções do tradutor_samsung.py. Assim existe uma regra só no projeto."""
    dias.sort(key=lambda d: d["dia"])
    p = pd.DataFrame([{c: d.get(c) for c in SINAIS} for d in dias])
    for c in SINAIS:
        p[c] = pd.to_numeric(p[c], errors="coerce")
    normais = {c: calcular_normal(p, c) for c in SINAIS}

    for i, d in enumerate(dias):
        normal, z = {}, {}
        for c in SINAIS:
            media, desvio, n = normais[c][i]
            normal[c] = {"media": limpar(media), "desvio": limpar(desvio), "dias_de_historico": n}
            z[c] = calcular_z(d.get(c), media, desvio)
        d["dado_completo"] = d.get("horas_medidas", 0) >= HORAS_MINIMAS
        desvios = achar_desvios(z, d.get("passos_na_hora_do_pico"), d["dado_completo"])
        d["normal"] = normal
        d["z"] = {c: limpar(v, 2) for c, v in z.items()}
        d["desvios"] = desvios
        d["alerta"] = {"tipos": desvios, "mensagem": None} if desvios else None


def gravar(paciente):
    """Grava num arquivo temporário e troca no fim: se cair no meio, a ficha antiga continua inteira."""
    temporario = CAMINHO_JSON + ".tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        json.dump(paciente, f, ensure_ascii=False, indent=2)
    os.replace(temporario, CAMINHO_JSON)


@app.route("/ping", methods=["GET"])
def ping():
    return jsonify({"status": "online", "servidor": "CuidaWatch Sync"}), 200


@app.route("/sync", methods=["POST"])
def sync_health():
    dados = request.get_json(force=True)

    with trava:
        with open(CAMINHO_JSON, encoding="utf-8") as f:
            paciente = json.load(f)

        novo, ultimo_reg = montar_dia(dados)
        juntar_dia(paciente["dias"], novo)
        recalcular(paciente["dias"])
        mantidos = preservar_textos(CAMINHO_JSON, paciente["dias"])

        paciente["atualizado_em"] = datetime.now().strftime("%Y-%m-%dT%H:%M")
        paciente["ultimo_registro"] = max(ultimo_reg, paciente.get("ultimo_registro") or "")
        gravar(paciente)

        sem_texto = [d["dia"] for d in paciente["dias"] if d["alerta"] and not d["alerta"]["mensagem"]]
        if sem_texto:
            # Espera terminar, para o próximo sync não gravar a ficha ao mesmo tempo
            subprocess.run([sys.executable, "gerar_alertas.py"])

    dia = next(d for d in paciente["dias"] if d["dia"] == novo["dia"])
    tipos = dia["alerta"]["tipos"] if dia["alerta"] else "nenhum"
    print(f"[{paciente['atualizado_em']}] Sync {novo['dia']} | último registro: {paciente['ultimo_registro']} | "
          f"horas: {dia['horas_medidas']} (completo: {dia['dado_completo']}) | alerta: {tipos} | "
          f"textos mantidos: {mantidos} | alertas sem texto: {len(sem_texto)}")
    return jsonify({"ok": True, "ultimo_registro": paciente["ultimo_registro"], "alerta": dia["alerta"]}), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
