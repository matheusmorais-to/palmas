# Vereadores de Palmas

Site com as propostas apresentadas pelos vereadores de Palmas (TO), feito com dados do [sistema da Câmara](https://palmas.nexlegis.com.br). Site independente: não é da Câmara nem da Prefeitura.

Todo dia, de madrugada, um robô baixa os dados de novo, confere e publica. Se a coleta vier incompleta ou estranha, ele não publica e o site fica com a última versão boa.

- `robo.py`: coleta e travas
- `testar_travas.py`: prova que as travas barram coletas ruins
- `salarios.py`: soma os salários na folha de pagamento da Câmara
- `montar.py`, `grupos.py`, `lugares.py`: montam o site
- `.github/workflows/robo.yml`: horário do robô
