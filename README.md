# ⌚ CuidaWatch — Backend Sync & Pipeline de Dados Biométricos

> **📌 Nota aos Visitantes:** Este repositório contém **exclusivamente os módulos de Backend (API de Sincronização) e Engenharia/Tratamento de Dados** desenvolvidos por mim dentro de um projeto multidisciplinar em equipe. O aplicativo mobile de coleta, o módulo de geração de textos por IA e a interface frontend foram desenvolvidos por outros integrantes e permanecem no repositório privado da equipe. Por não estar conectado ao aplicativo mobile ou aos dados sensíveis reais de pacientes nesta vitrine, o objetivo deste repositório é demonstrar a **arquitetura do pipeline ETL, cálculos estatísticos de saúde e sincronização em tempo real**.

---

## 🎯 Sobre o Projeto

O **CuidaWatch** é uma solução de monitoramento contínuo de saúde que coleta dados biométricos de smartwatches (**Samsung Galaxy Fit3 / Samsung Health**) — como frequência cardíaca, passos e horas de sono — para detectar anomalias e gerar alertas preventivos para pacientes e familiares.

### 🧩 Minhas Responsabilidades no Projeto
Atuei no desenvolvimento do núcleo de processamento estatístico e na API de sincronização contínua:
* **Pipeline ETL & Tratamento de Dados (`tradutor_samsung.py`):** Extração, filtragem por dispositivo (`deviceuuid`), conversão de fuso horário (UTC para Brasília), agregação horária/diária e limpeza de dados brutos exportados do Samsung Health utilizando **Pandas**.
* **Motor de Detecção de Anomalias (Z-Score):** Cálculo dinâmico da linha de base individual ("normal") com janela histórica mínima de 7 dias e detecção automática de desvios críticos (`bpm_max`, `passos` e `sono_horas`), cruzando picos cardíacos com atividade física (`passos_na_hora_do_pico`).
* **API de Sincronização Contínua (`servidor_sync.py`):** Servidor **Flask** que recebe os dados enviados pelo aplicativo mobile, mescla registros diários, recalcula toda a série histórica com a mesma regra do ETL, controla concorrência (`threading.Lock`) e realiza escrita atômica em JSON.

---

## 🛠️ Tecnologias Utilizadas

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?style=for-the-badge&logo=flask&logoColor=white)
![Pandas](https://img.shields.io/badge/Pandas-150458?style=for-the-badge&logo=pandas&logoColor=white)
![JSON](https://img.shields.io/badge/JSON-000000?style=for-the-badge&logo=json&logoColor=white)

---

## 🏗️ Arquitetura & Fluxo do Sistema

Os dois módulos trabalham de forma integrada compartilhando exatamente as mesmas regras matemáticas de cálculo de linha de base e desvios:

```text
[ Exportação Samsung Health (CSVs) ]          [ App CuidaWatch Sync (Celular) ]
                 │                                              │
                 ▼                                              ▼  (POST /sync - JSON)
  [ tradutor_samsung.py (Pandas ETL) ]            [ servidor_sync.py (API Flask) ]
                 │                                              │
                 └──────────────────────┬───────────────────────┘
                                        ▼  (Escrita Atômica / Thread-Safe)
                        [ Ficha Biométrica do Paciente (.json) ]
```
## Diagrama de arquitetura
<img width="1987" height="1125" alt="image" src="https://github.com/user-attachments/assets/d4ef284d-b86f-41de-ba9e-008557989005" />

---
## 🛣️ Endpoints da API

Abaixo está o mapeamento completo das rotas REST desenvolvidas, organizadas por domínio funcional:

### 🔐 Autenticação (`/auth`)
| Método | Rota | Descrição 
| :--- | :--- | :--- | 
| `GET` | `/ping` | Healthcheck que retorna o status online do servidor de sincronização
### 👥 Usuários & Vínculos Familiares (`/usuarios`)
| Método | Rota | Descrição
| :--- | :--- | :--- |
| `POST` | `/sync` | Recebe payload JSON do app mobile (batimentos, passos_por_hora, sono_horas), mescla com o dia existente, recalcula os Z-scores de toda a série histórica com controle de concorrência (Lock) e atualiza a ficha do paciente
---

## 👨‍💻 Autor
Desenvolvido por Murilo — Responsável pela API de Sincronização e Pipeline de Dados do CuidaWatch.
