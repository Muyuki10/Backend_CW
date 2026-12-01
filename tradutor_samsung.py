import os
import json
import glob
import pandas as pd
from datetime import datetime
from preservar import preservar_textos
from dotenv import load_dotenv

# Configurações do Paciente e Parâmetros do CuidaWatch (iguais ao exportar_json.py)
ID_PACIENTE = os.getenv("PACIENTE")
DEVICE_FIT3 = os.getenv("DEVICE")  # UUID da sua Galaxy Fit3 no Samsung Health
PASTA_EXPORTACAO = os.getenv("PASTA")  # Coloque os CSVs extraídos aqui (e adicione no .gitignore!)
SAIDA_JSON = f"dados_prontos/json/paciente_{ID_PACIENTE}.json"

MIN_HISTORICO = 7
LIMITE_Z = 2
PASSOS_HORA_EXERCICIO = 1000
HORAS_MINIMAS = 20


def encontrar_arquivo(padrao):
    arquivos = glob.glob(os.path.join(PASTA_EXPORTACAO, padrao))
    if not arquivos:
        raise FileNotFoundError(f"Nenhum arquivo encontrado para o padrão: {padrao} na pasta '{PASTA_EXPORTACAO}'")
    return sorted(arquivos)[-1]


def limpar(valor, casas=1):
    if valor is None or pd.isna(valor):
        return None
    return round(float(valor), casas)


def limpar_int(valor):
    if valor is None or pd.isna(valor):
        return None
    return int(round(float(valor)))


def calcular_normal(p, coluna):
    normais = []
    for i in range(len(p)):
        anteriores = p.iloc[:i]
        valores = anteriores[coluna].dropna()
        n = len(valores)
        if n >= MIN_HISTORICO:
            normais.append((valores.mean(), valores.std(), n))
        else:
            normais.append((None, None, n))
    return normais


def calcular_z(valor, media, desvio):
    if media is None or pd.isna(valor) or not desvio:
        return None
    return (valor - media) / desvio


def achar_desvios(z, passos_na_hora_do_pico, dado_completo):
    desvios = []
    if z["bpm_max"] is not None and z["bpm_max"] > LIMITE_Z:
        if passos_na_hora_do_pico is None:
            desvios.append("pico_sem_dados_de_passos")
        elif passos_na_hora_do_pico >= PASSOS_HORA_EXERCICIO:
            desvios.append("pico_com_exercicio")
        else:
            desvios.append("pico_sem_atividade")
    if dado_completo:
        if z["passos"] is not None and z["passos"] < -LIMITE_Z:
            desvios.append("poucos_passos")
        if z["sono_horas"] is not None and z["sono_horas"] < -LIMITE_Z:
            desvios.append("pouco_sono")
    return desvios


def main():
    # 1. Ler Batimentos Cardíacos (Samsung Health grava timestamps em UTC; ajustamos -3h para Brasília)
    arq_hr = encontrar_arquivo("com.samsung.shealth.tracker.heart_rate.*.csv")
    df_hr = pd.read_csv(arq_hr, skiprows=1, index_col=False)
    df_hr = df_hr[df_hr["com.samsung.health.heart_rate.deviceuuid"] == DEVICE_FIT3].copy()
    df_hr["dt"] = pd.to_datetime(df_hr["com.samsung.health.heart_rate.start_time"]) - pd.Timedelta(hours=3)
    df_hr["bpm"] = pd.to_numeric(df_hr["com.samsung.health.heart_rate.heart_rate"], errors="coerce")
    df_hr = df_hr.dropna(subset=["dt", "bpm"])
    df_hr["dia"] = df_hr["dt"].dt.strftime("%Y-%m-%d")
    df_hr["hora_dt"] = df_hr["dt"].dt.floor("h")

    # 2. Ler Passos por Minuto (para calcular passos por hora e identificar exercício no pico de BPM)
    arq_st = encontrar_arquivo("com.samsung.shealth.tracker.pedometer_step_count.*.csv")
    df_st = pd.read_csv(arq_st, skiprows=1, index_col=False)
    df_st = df_st[df_st["com.samsung.health.step_count.deviceuuid"] == DEVICE_FIT3].copy()
    df_st["dt"] = pd.to_datetime(df_st["com.samsung.health.step_count.start_time"]) - pd.Timedelta(hours=3)
    df_st["passos"] = pd.to_numeric(df_st["com.samsung.health.step_count.count"], errors="coerce").fillna(0)
    df_st["dia"] = df_st["dt"].dt.strftime("%Y-%m-%d")
    df_st["hora_dt"] = df_st["dt"].dt.floor("h")

    # 3. Ler Resumo Diário de Passos (cobre todo o histórico de 3+ meses)
    arq_ped = encontrar_arquivo("com.samsung.shealth.tracker.pedometer_day_summary.*.csv")
    df_ped = pd.read_csv(arq_ped, skiprows=1, index_col=False)
    df_ped = df_ped[df_ped["deviceuuid"] == DEVICE_FIT3].copy()
    df_ped["dia"] = pd.to_datetime(df_ped["day_time"]).dt.strftime("%Y-%m-%d")
    passos_resumo = df_ped.groupby("dia", as_index=False)["step_count"].max().rename(columns={"step_count": "passos_resumo"})

    # 4. Ler Sono (atribuído ao dia em que você acordou, padrão do Fitbit/CuidaWatch)
    arq_sl = encontrar_arquivo("com.samsung.shealth.sleep.*.csv")
    df_sl = pd.read_csv(arq_sl, skiprows=1, index_col=False)
    df_sl["end_dt"] = pd.to_datetime(df_sl["com.samsung.health.sleep.end_time"]) - pd.Timedelta(hours=3)
    df_sl["dia"] = df_sl["end_dt"].dt.strftime("%Y-%m-%d")
    df_sl["sono_horas"] = pd.to_numeric(df_sl["sleep_duration"], errors="coerce") / 60.0
    sono_diario = df_sl.groupby("dia", as_index=False)["sono_horas"].sum()

    # 5. Agregar por hora e por dia
    hr_hora = df_hr.groupby(["dia", "hora_dt"], as_index=False)["bpm"].mean()
    st_hora = df_st.groupby(["dia", "hora_dt"], as_index=False)["passos"].sum()
    h = hr_hora.merge(st_hora, on=["dia", "hora_dt"], how="left")

    hr_diario = df_hr.groupby("dia", as_index=False).agg(
        bpm_medio=("bpm", "mean"),
        bpm_min=("bpm", "min"),
        bpm_max=("bpm", "max"),
    )
    st_diario = df_st.groupby("dia", as_index=False)["passos"].sum()

    # Unificar tabela diária
    p = hr_diario.merge(st_diario, on="dia", how="outer")
    p = p.merge(passos_resumo, on="dia", how="outer")
    p["passos"] = p["passos"].fillna(p["passos_resumo"])
    p = p.merge(sono_diario, on="dia", how="left")
    p = p.sort_values("dia").reset_index(drop=True)

    # 6. Calcular linha de base ("normal") e desvios (Z-score)
    SINAIS = ["bpm_max", "passos", "sono_horas"]
    normais = {col: calcular_normal(p, col) for col in SINAIS}

    dias = []
    for i, linha in p.iterrows():
        # Mantém apenas dias completos com os 3 sinais (igual ao exportar_json.py)
        if pd.isna(linha["sono_horas"]) or pd.isna(linha["bpm_max"]):
            continue

        horas = h[h["dia"] == linha["dia"]].sort_values("hora_dt")

        if len(horas) > 0:
            pico = horas.loc[horas["bpm"].idxmax()]
            hora_do_pico = int(pico["hora_dt"].hour)
            bpm_hora_do_pico = limpar(pico["bpm"])
            passos_na_hora_do_pico = limpar_int(pico["passos"])
        else:
            hora_do_pico = bpm_hora_do_pico = passos_na_hora_do_pico = None

        normal = {}
        z = {}
        for col in SINAIS:
            media, desvio, n = normais[col][i]
            normal[col] = {"media": limpar(media), "desvio": limpar(desvio), "dias_de_historico": n}
            z[col] = calcular_z(linha[col], media, desvio)

        horas_medidas = len(horas)
        dado_completo = horas_medidas >= HORAS_MINIMAS
        desvios = achar_desvios(z, passos_na_hora_do_pico, dado_completo)

        dias.append({
            "dia": linha["dia"],
            "simulado": False,
            "bpm_medio": limpar(linha["bpm_medio"]),
            "bpm_min": limpar_int(linha["bpm_min"]),
            "bpm_max": limpar_int(linha["bpm_max"]),
            "passos": limpar_int(linha["passos"]),
            "sono_horas": limpar(linha["sono_horas"]),
            "horas_medidas": horas_medidas,
            "dado_completo": dado_completo,
            "hora_do_pico": hora_do_pico,
            "bpm_hora_do_pico": bpm_hora_do_pico,
            "passos_na_hora_do_pico": passos_na_hora_do_pico,
            "batimentos_por_hora": [
                {
                    "hora": int(r["hora_dt"].hour),
                    "bpm": limpar(r["bpm"]),
                    "passos": limpar_int(r["passos"]),
                    "simulado": False,
                }
                for _, r in horas.iterrows()
            ],
            "normal": normal,
            "z": {col: limpar(valor, 2) for col, valor in z.items()},
            "desvios": desvios,
            "alerta": {"tipos": desvios, "mensagem": None} if desvios else None,
        })

        ficha = {
        "id": str(ID_PACIENTE),
        "atualizado_em": datetime.now().isoformat(timespec="minutes"),
        "ultimo_registro": df_hr["dt"].max().isoformat(timespec="minutes"),
        "dias": dias,
    }
    os.makedirs(os.path.dirname(SAIDA_JSON), exist_ok=True)
    mantidos = preservar_textos(SAIDA_JSON, dias)
    temporario = SAIDA_JSON + ".tmp"
    with open(temporario, "w", encoding="utf-8") as f:
        json.dump(ficha, f, ensure_ascii=False, indent=2)
    os.replace(temporario, SAIDA_JSON)

    com_alerta = [d for d in dias if d["alerta"]]
    print(f"Paciente {ID_PACIENTE}: {len(dias)} dias exportados, {len(com_alerta)} com alerta")
    print(f"   textos da IA mantidos: {mantidos}")
    for d in com_alerta:
        print(f"   {d['dia']} | {', '.join(d['desvios'])} | z_bpm_max={d['z']['bpm_max']}"
              f" | pico às {d['hora_do_pico']}h, {d['passos_na_hora_do_pico']} passos")


if __name__ == "__main__":
    main()