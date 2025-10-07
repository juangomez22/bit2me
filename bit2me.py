# ============================================
# PARTE 1: Instalación de librerías
# ============================================
# Ejecuta esto primero en una celda de Colab:
"""
!pip install ccxt flask flask-cors pyngrok pandas -q
"""

# ============================================
# PARTE 2: Importaciones y configuración
# ============================================
import ccxt
import pandas as pd
from datetime import datetime, timedelta
from flask import Flask, jsonify, send_file
from flask_cors import CORS
from pyngrok import ngrok
import threading
import io
import os

# ============================================
# PARTE 3: Funciones para obtener datos
# ============================================

def fetch_ohlcv_data(exchange_name, symbol, days=30):
    """
    Obtiene datos OHLCV de un exchange específico
    
    Args:
        exchange_name: nombre del exchange (ej: 'binance', 'coinbase', 'kraken', 'kucoin', etc.)
        symbol: par de trading (ej: 'BTC/USDT')
        days: días históricos a obtener
    """
    try:
        # Inicializar exchange dinámicamente
        exchange_class = getattr(ccxt, exchange_name.lower())
        exchange = exchange_class()
        
        # Calcular timestamp de inicio
        since = exchange.milliseconds() - (days * 24 * 60 * 60 * 1000)
        
        # Obtener datos OHLCV (timeframe diario)
        ohlcv = exchange.fetch_ohlcv(symbol, '1d', since=since, limit=days)
        
        # Convertir a DataFrame
        df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        
        # Convertir timestamp a fecha legible
        df['date'] = pd.to_datetime(df['timestamp'], unit='ms')
        
        # Agregar columnas de identificación
        df['exchange'] = exchange_name
        df['symbol'] = symbol
        
        # Reordenar columnas
        df = df[['date', 'exchange', 'symbol', 'open', 'high', 'low', 'close', 'volume']]
        
        return df
    
    except Exception as e:
        print(f"Error obteniendo datos de {exchange_name} - {symbol}: {str(e)}")
        return pd.DataFrame()


def fetch_all_data():
    """Obtiene todos los datos de todos los exchanges y pares configurados"""
    # ⭐ MODIFICA ESTA LISTA para agregar más exchanges
    exchanges = ['binance', 'coinbase']
    
    # ⭐ MODIFICA ESTA LISTA para agregar más pares
    symbols = ['BTC/USDT', 'ETH/USDT']
    
    all_data = []
    
    for exchange in exchanges:
        for symbol in symbols:
            print(f"Obteniendo datos de {exchange} - {symbol}...")
            df = fetch_ohlcv_data(exchange, symbol, days=30)
            if not df.empty:
                all_data.append(df)
    
    # Combinar todos los DataFrames
    if all_data:
        combined_df = pd.concat(all_data, ignore_index=True)
        print(f"\n✅ Total de registros obtenidos: {len(combined_df)}")
        return combined_df
    else:
        print("❌ No se obtuvieron datos")
        return pd.DataFrame()


def save_to_csv(df, filename='crypto_ohlcv_data.csv'):
    """Guarda el DataFrame en un archivo CSV"""
    df.to_csv(filename, index=False)
    print(f"✅ Datos guardados en {filename}")


# ============================================
# PARTE 3.5: Cálculos de análisis
# ============================================

def calculate_analysis(df):
    """
    Calcula rendimiento diario y volatilidad para cada crypto-exchange
    
    Args:
        df: DataFrame con datos OHLCV
        
    Returns:
        DataFrame con análisis por fecha y DataFrame con volatilidades
    """
    if df is None or df.empty:
        return pd.DataFrame(), pd.DataFrame()
    
    # DataFrame para almacenar resultados con rendimientos
    analysis_list = []
    volatility_list = []
    
    # Agrupar por exchange y symbol
    for (exchange, symbol), group in df.groupby(['exchange', 'symbol']):
        # Ordenar por fecha
        group = group.sort_values('date').reset_index(drop=True)
        
        # Calcular rendimiento: (close_t - close_t-1) / close_t-1
        group['rendimiento'] = group['close'].pct_change()
        
        # Agregar datos al análisis
        for _, row in group.iterrows():
            analysis_list.append({
                'date': row['date'],
                'exchange': exchange,
                'symbol': symbol,
                'close': row['close'],
                'rendimiento': row['rendimiento']
            })
        
        # Calcular volatilidad (desviación estándar de los rendimientos)
        # Eliminamos el primer valor NaN del rendimiento
        rendimientos = group['rendimiento'].dropna()
        volatilidad = rendimientos.std()
        
        volatility_list.append({
            'exchange': exchange,
            'symbol': symbol,
            'volatilidad': volatilidad,
            'num_observaciones': len(rendimientos)
        })
    
    # Crear DataFrames
    analysis_df = pd.DataFrame(analysis_list)
    volatility_df = pd.DataFrame(volatility_list)
    
    print(f"\n📊 Análisis calculado:")
    print(f"   - Rendimientos diarios: {len(analysis_df)} registros")
    print(f"   - Volatilidades: {len(volatility_df)} métricas")
    
    return analysis_df, volatility_df


# ============================================
# PARTE 4: API Flask
# ============================================

app = Flask(__name__)
CORS(app)  # Habilitar CORS para n8n

# Variables globales para almacenar datos
crypto_data = None
crypto_analysis = None


@app.route('/')
def home():
    """Endpoint raíz con información de la API"""
    return jsonify({
        'message': 'API de Datos Crypto OHLCV',
        'endpoints': {
            '/api/data': 'Obtiene datos OHLCV en formato JSON',
            '/api/csv': 'Descarga datos OHLCV en formato CSV',
            '/api/analysis': 'Obtiene análisis con rendimientos y volatilidad en JSON',
            '/api/analysis/csv': 'Descarga análisis en formato CSV',
            '/api/volatility': 'Obtiene solo las volatilidades por crypto-exchange',
            '/api/refresh': 'Actualiza los datos desde los exchanges',
            '/api/stats': 'Estadísticas de los datos'
        }
    })


@app.route('/api/data')
def get_data():
    """Retorna datos en formato JSON"""
    if crypto_data is None or crypto_data.empty:
        return jsonify({'error': 'No hay datos disponibles'}), 404
    
    # Convertir DataFrame a dict con fechas en string
    data_dict = crypto_data.copy()
    data_dict['date'] = data_dict['date'].dt.strftime('%Y-%m-%d')
    
    return jsonify({
        'total_records': len(crypto_data),
        'data': data_dict.to_dict(orient='records')
    })


@app.route('/api/csv')
def get_csv():
    """Retorna datos en formato CSV para descarga"""
    if crypto_data is None or crypto_data.empty:
        return jsonify({'error': 'No hay datos disponibles'}), 404
    
    # Crear CSV en memoria
    output = io.StringIO()
    crypto_data.to_csv(output, index=False)
    output.seek(0)
    
    # Convertir a bytes
    mem = io.BytesIO()
    mem.write(output.getvalue().encode('utf-8'))
    mem.seek(0)
    
    return send_file(
        mem,
        mimetype='text/csv',
        as_attachment=True,
        download_name='crypto_ohlcv_data.csv'
    )


@app.route('/api/refresh')
def refresh_data():
    """Actualiza los datos obteniendo información fresca de los exchanges"""
    global crypto_data, crypto_analysis
    crypto_data = fetch_all_data()
    
    if crypto_data is not None and not crypto_data.empty:
        # Calcular análisis
        analysis_df, volatility_df = calculate_analysis(crypto_data)
        
        # Combinar análisis con volatilidades
        crypto_analysis = analysis_df.merge(
            volatility_df[['exchange', 'symbol', 'volatilidad']], 
            on=['exchange', 'symbol'], 
            how='left'
        )
        
        return jsonify({
            'message': 'Datos actualizados exitosamente',
            'total_records': len(crypto_data),
            'analysis_records': len(crypto_analysis)
        })
    else:
        return jsonify({'error': 'Error al actualizar datos'}), 500


@app.route('/api/analysis')
def get_analysis():
    """Retorna análisis con rendimientos y volatilidad en formato JSON"""
    if crypto_analysis is None or crypto_analysis.empty:
        return jsonify({'error': 'No hay datos de análisis disponibles'}), 404
    
    # Convertir DataFrame a dict con fechas en string
    data_dict = crypto_analysis.copy()
    data_dict['date'] = data_dict['date'].dt.strftime('%Y-%m-%d')
    
    return jsonify({
        'total_records': len(crypto_analysis),
        'data': data_dict.to_dict(orient='records')
    })


@app.route('/api/analysis/csv')
def get_analysis_csv():
    """Retorna análisis en formato CSV para descarga"""
    if crypto_analysis is None or crypto_analysis.empty:
        return jsonify({'error': 'No hay datos de análisis disponibles'}), 404
    
    # Crear CSV en memoria
    output = io.StringIO()
    crypto_analysis.to_csv(output, index=False)
    output.seek(0)
    
    # Convertir a bytes
    mem = io.BytesIO()
    mem.write(output.getvalue().encode('utf-8'))
    mem.seek(0)
    
    return send_file(
        mem,
        mimetype='text/csv',
        as_attachment=True,
        download_name='crypto_analysis.csv'
    )


@app.route('/api/volatility')
def get_volatility():
    """Retorna solo las volatilidades por crypto-exchange"""
    if crypto_analysis is None or crypto_analysis.empty:
        return jsonify({'error': 'No hay datos de análisis disponibles'}), 404
    
    # Obtener volatilidades únicas
    volatility_summary = crypto_analysis[['exchange', 'symbol', 'volatilidad']].drop_duplicates()
    
    return jsonify({
        'total_combinations': len(volatility_summary),
        'volatilities': volatility_summary.to_dict(orient='records')
    })


@app.route('/api/stats')
def get_stats():
    """Retorna estadísticas de los datos"""
    if crypto_data is None or crypto_data.empty:
        return jsonify({'error': 'No hay datos disponibles'}), 404
    
    stats = {
        'ohlcv_data': {
            'total_records': len(crypto_data),
            'exchanges': crypto_data['exchange'].unique().tolist(),
            'symbols': crypto_data['symbol'].unique().tolist(),
            'date_range': {
                'start': crypto_data['date'].min().strftime('%Y-%m-%d'),
                'end': crypto_data['date'].max().strftime('%Y-%m-%d')
            },
            'records_by_exchange': crypto_data['exchange'].value_counts().to_dict(),
            'records_by_symbol': crypto_data['symbol'].value_counts().to_dict()
        }
    }
    
    # Agregar estadísticas de análisis si existen
    if crypto_analysis is not None and not crypto_analysis.empty:
        volatility_summary = crypto_analysis[['exchange', 'symbol', 'volatilidad']].drop_duplicates()
        
        stats['analysis_data'] = {
            'total_analysis_records': len(crypto_analysis),
            'volatilities': volatility_summary.to_dict(orient='records'),
            'avg_volatility': float(volatility_summary['volatilidad'].mean()),
            'max_volatility': float(volatility_summary['volatilidad'].max()),
            'min_volatility': float(volatility_summary['volatilidad'].min())
        }
    
    return jsonify(stats)


# ============================================
# PARTE 5: Función principal
# ============================================

def run_flask():
    """Ejecuta el servidor Flask"""
    app.run(port=5000)


def main():
    """Función principal que inicia todo el proceso"""
    global crypto_data, crypto_analysis
    
    print("=" * 50)
    print("🚀 Iniciando sistema de datos Crypto OHLCV")
    print("=" * 50)
    
    # 1. Obtener datos
    print("\n📊 Obteniendo datos de exchanges...")
    crypto_data = fetch_all_data()
    
    if crypto_data is not None and not crypto_data.empty:
        # 2. Guardar CSV de datos brutos
        save_to_csv(crypto_data, 'crypto_ohlcv_data.csv')
        
        # 3. Calcular análisis (rendimientos y volatilidad)
        print("\n🔬 Calculando rendimientos y volatilidad...")
        analysis_df, volatility_df = calculate_analysis(crypto_data)
        
        # Combinar análisis con volatilidades
        crypto_analysis = analysis_df.merge(
            volatility_df[['exchange', 'symbol', 'volatilidad']], 
            on=['exchange', 'symbol'], 
            how='left'
        )
        
        # 4. Guardar CSV de análisis
        save_to_csv(crypto_analysis, 'crypto_analysis.csv')
        
        # 5. Mostrar preview de datos
        print("\n📋 Vista previa de datos OHLCV:")
        print(crypto_data.head(5))
        
        print("\n📈 Vista previa de análisis:")
        print(crypto_analysis.head(10))
        
        print("\n📊 Volatilidades calculadas:")
        print(volatility_df)
        
        # 6. Configurar ngrok
        print("\n🌐 Configurando túnel público con ngrok...")
        
        # Configurar token de ngrok
        ngrok.set_auth_token("33YmksQosVYskIj8VWmy6pJd6FC_5zDc5a2c71iZ3D5hEtDuW")
        
        # Crear túnel público
        try:
            public_url = ngrok.connect(5000)
            print(f"\n✅ ¡API pública disponible en: {public_url}")
            print(f"\n📌 Endpoints disponibles:")
            print(f"   🔹 Datos OHLCV:")
            print(f"      - {public_url}/api/data (JSON)")
            print(f"      - {public_url}/api/csv (CSV)")
            print(f"\n   🔹 Análisis (rendimientos + volatilidad):")
            print(f"      - {public_url}/api/analysis (JSON)")
            print(f"      - {public_url}/api/analysis/csv (CSV) ⭐")
            print(f"      - {public_url}/api/volatility (Solo volatilidades)")
            print(f"\n   🔹 Utilidades:")
            print(f"      - {public_url}/api/refresh (Actualizar datos)")
            print(f"      - {public_url}/api/stats (Estadísticas)")
            print(f"\n💡 Usa estas URLs en n8n para consultar los datos")
        except Exception as e:
            print(f"\n⚠️  Error con ngrok: {str(e)}")
            print("    Configura tu token de ngrok primero")
        
        # 7. Iniciar servidor Flask en un thread
        print("\n🔄 Iniciando servidor Flask...")
        flask_thread = threading.Thread(target=run_flask, daemon=True)
        flask_thread.start()
        
        print("\n✅ ¡Sistema iniciado correctamente!")
        print("⏸️  Mantén esta celda ejecutándose para que el API esté disponible")
        
    else:
        print("\n❌ No se pudieron obtener datos")


# ============================================
# PARTE 6: Ejecución
# ============================================

if __name__ == "__main__":
    main()
    
    # Mantener el script corriendo
    import time
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n\n👋 Cerrando servidor...")