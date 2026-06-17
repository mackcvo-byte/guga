import pandas as pd
import numpy as np
import akshare as ak
import matplotlib.pyplot as plt
import time
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import pickle

# ================= 设置中文显示 =================
plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False

# ================= 配置 =================
CACHE_DIR = "stock_cache"
WATCHLIST_FILE = "watchlist.csv"
CACHE_INDEX_FILE = os.path.join(CACHE_DIR, "cache_index.pkl")

# 创建缓存目录
if not os.path.exists(CACHE_DIR):
    os.makedirs(CACHE_DIR)

# ================= 缓存管理函数 =================
def load_cache_index():
    """加载缓存索引"""
    if os.path.exists(CACHE_INDEX_FILE):
        with open(CACHE_INDEX_FILE, 'rb') as f:
            return pickle.load(f)
    return {}

def save_cache_index(cache_index):
    """保存缓存索引"""
    with open(CACHE_INDEX_FILE, 'wb') as f:
        pickle.dump(cache_index, f)

def get_cache_filename(symbol):
    """获取缓存文件路径"""
    return os.path.join(CACHE_DIR, f"{symbol}_cache.csv")

def load_cached_data(symbol, start_date, end_date):
    """
    从缓存加载数据，如果缓存过期则返回None
    """
    cache_index = load_cache_index()
    
    if symbol in cache_index:
        cache_info = cache_index[symbol]
        cache_file = cache_info.get('file')
        cache_date = cache_info.get('date')
        
        # 检查缓存是否存在且是今天的
        if os.path.exists(cache_file) and cache_date == datetime.now().strftime("%Y-%m-%d"):
            try:
                df = pd.read_csv(cache_file)
                print(f"✓ {symbol} 从缓存加载")
                return df
            except:
                pass
    
    return None

def save_cached_data(symbol, df):
    """
    保存数据到缓存
    """
    cache_file = get_cache_filename(symbol)
    df.to_csv(cache_file, index=False)
    
    # 更新缓存索引
    cache_index = load_cache_index()
    cache_index[symbol] = {
        'file': cache_file,
        'date': datetime.now().strftime("%Y-%m-%d"),
        'rows': len(df)
    }
    save_cache_index(cache_index)
    print(f"✓ {symbol} 已缓存 ({len(df)} 行)")

# ================= 核心策略函数 =================
def check_stock_strategy(symbol):
    """
    检查单只股票是否符合'一买'策略
    先尝试从缓存加载，缓存不存在才从网络获取
    """
    try:
        # 先试图从缓存加载
        df = load_cached_data(symbol, "20250601", "20260616")
        
        # 如果缓存不存在，从网络获取
        if df is None:
            df = ak.stock_zh_a_daily(symbol=symbol, start_date="20250601", end_date="20260616")
            
            if df is None or df.empty:
                return False, None, None
            
            # 保存到缓存
            save_cached_data(symbol, df)
        
        # 重命名列
        if '开盘' in df.columns:
            df = df.rename(columns={
                '开盘': 'open', '最高': 'high', '最低': 'low',
                '收盘': 'close', '成交量': 'volume', '日期': 'date'
            })
        
        # 确保按时间排序
        if 'date' in df.columns:
            df = df.sort_values('date').reset_index(drop=True)
        else:
            return False, None, None
        
        # 计算指标
        df['ma5'] = df['close'].rolling(window=5).mean()
        df['ma10'] = df['close'].rolling(window=10).mean()
        df['ma20'] = df['close'].rolling(window=20).mean()
        
        # MACD
        df['ema12'] = df['close'].ewm(span=12, adjust=False).mean()
        df['ema26'] = df['close'].ewm(span=26, adjust=False).mean()
        df['dif'] = df['ema12'] - df['ema26']
        df['dea'] = df['dif'].ewm(span=9, adjust=False).mean()
        df['macd'] = 2 * (df['dif'] - df['dea'])
        
        signal_found = False
        signal_date = ""
        
        # 策略逻辑循环
        for i in range(20, len(df)):
            is_downtrend = df['ma5'].iloc[i] < df['ma10'].iloc[i] < df['ma20'].iloc[i]
            
            if is_downtrend:
                recent_low = df['low'].iloc[i-5:i].min()
                price_new_low = df['low'].iloc[i] < recent_low
                
                recent_min_macd = df['macd'].iloc[i-5:i].min()
                macd_not_new_low = (df['macd'].iloc[i] > recent_min_macd) and (df['macd'].iloc[i] < 0)
                
                is_turning = df['close'].iloc[i] > df['open'].iloc[i]
                
                if price_new_low and macd_not_new_low and is_turning:
                    signal_found = True
                    signal_date = str(df['date'].iloc[i])
        
        return signal_found, df, signal_date
        
    except Exception as e:
        print(f"  ✗ {symbol} 处理失败: {str(e)[:50]}")
        return False, None, None

# ================= 可视化函数 =================
def plot_signal(df, symbol, date):
    """绘制选中股票的K线和MACD"""
    df['date_str'] = df['date'].astype(str)
    
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    
    # 上图：K线与均线
    ax1.plot(df['date_str'], df['close'], label='Close Price', color='black')
    ax1.plot(df['date_str'], df['ma5'], label='MA5', linestyle='--', alpha=0.7)
    ax1.plot(df['date_str'], df['ma20'], label='MA20', linestyle='--', alpha=0.7)
    
    # 标记买点
    signal_point = df[df['date_str'] == str(date)]
    if not signal_point.empty:
        ax1.scatter(signal_point['date_str'], signal_point['close'], color='red', marker='^', s=150, label=f'Buy Signal ({date})', zorder=5)
        ax1.annotate(f'Price: {signal_point["close"].values[0]:.2f}',
                     xy=(str(date), signal_point['close'].values[0]),
                     xytext=(10, 10), textcoords='offset points', fontsize=12, color='red', weight='bold')
    
    ax1.set_title(f'{symbol} - One Buy Signal Analysis')
    ax1.legend()
    ax1.grid(True, alpha=0.3)
    
    # 下图：MACD
    colors = ['red' if val >= 0 else 'green' for val in df['macd']]
    ax2.bar(df['date_str'], df['macd'], color=colors, alpha=0.6, label='MACD Histogram')
    ax2.plot(df['date_str'], df['dif'], label='DIF', color='blue')
    ax2.plot(df['date_str'], df['dea'], label='DEA', color='orange')
    ax2.axhline(0, color='black', linewidth=0.5)
    ax2.legend()
    ax2.grid(True, alpha=0.3)
    
    plt.gca().xaxis.set_major_locator(plt.MultipleLocator(15))
    plt.xticks(rotation=45)
    
    plt.tight_layout()
    plt.show()

# ================= 单个股票分析函数（用于多线程） =================
def analyze_single_stock(symbol, name):
    """分析单个股票，返回结果"""
    is_buy, data, date = check_stock_strategy(symbol)
    return {
        'symbol': symbol,
        'name': name,
        'is_buy': is_buy,
        'data': data,
        'date': date
    }

# ================= 主程序：从观察列表扫描 =================
def run_market_scan_from_watchlist(max_workers=3):
    """
    从watchlist.csv扫描股票
    使用多线程加速分析
    """
    
    # 检查watchlist文件是否存在
    if not os.path.exists(WATCHLIST_FILE):
        print(f"❌ 错误：找不到 {WATCHLIST_FILE}")
        print("请创建 watchlist.csv 文件，格式如下:")
        print("code,name")
        print("000858,五粮液")
        print("600519,贵州茅台")
        return
    
    # 加载观察列表
    try:
        watchlist = pd.read_csv(WATCHLIST_FILE)
        print(f"✓ 已加载观察列表: {len(watchlist)} 只股票\n")
    except Exception as e:
        print(f"❌ 加载watchlist失败: {e}")
        return
    
    # 格式化股票代码
    stocks_to_analyze = []
    for idx, row in watchlist.iterrows():
        code = str(row['code']).zfill(6)
        name = row['name']
        
        if code.startswith('60') or code.startswith('688'):
            symbol = f"sh{code}"
        elif code.startswith('00') or code.startswith('30'):
            symbol = f"sz{code}"
        elif code.startswith('8') or code.startswith('43'):
            symbol = f"bj{code}"
        else:
            symbol = f"sh{code}"
        
        stocks_to_analyze.append((symbol, name))
    
    print(f"📊 开始扫描 {len(stocks_to_analyze)} 只股票...\n")
    print(f"使用 {max_workers} 线程并行处理\n")
    
    found_stocks = []
    start_time = time.time()
    
    # 使用多线程加速
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(analyze_single_stock, symbol, name): (symbol, name) 
                  for symbol, name in stocks_to_analyze}
        
        completed = 0
        for future in as_completed(futures):
            completed += 1
            symbol, name = futures[future]
            try:
                result = future.result()
                
                print(f"[{completed}/{len(stocks_to_analyze)}] {result['name']} ({result['symbol']})", end="")
                
                if result['is_buy']:
                    print(f" ��� 发现信号！ ({result['date']})")
                    found_stocks.append(result)
                    # 立即绘图展示
                    if result['data'] is not None:
                        plot_signal(result['data'], result['symbol'], result['date'])
                else:
                    print(" ⏭️  无信号")
                    
            except Exception as e:
                print(f"[{completed}/{len(stocks_to_analyze)}] {name} 错误: {str(e)[:30]}")
    
    elapsed = time.time() - start_time
    
    # 总结
    print("\n" + "="*60)
    print(f"📈 扫描完成！耗时: {elapsed:.1f} 秒")
    print(f"共发现 {len(found_stocks)} 只符合条件的股票")
    
    if found_stocks:
        print("\n🎯 符合条件的股票:")
        for stock in found_stocks:
            print(f"  • {stock['name']} ({stock['symbol']}) - {stock['date']}")
    
    # 保存结果到文件
    if found_stocks:
        results_df = pd.DataFrame([{
            'symbol': s['symbol'],
            'name': s['name'],
            'signal_date': s['date']
        } for s in found_stocks])
        results_df.to_csv('scan_results.csv', index=False)
        print(f"\n✓ 结果已保存到 scan_results.csv")
    
    print(f"✓ 缓存已保存到 {CACHE_DIR}/ 目录")
    print("  下次运行将直接使用缓存，无需重新下载\n")

# ================= 执行 =================
if __name__ == "__main__":
    run_market_scan_from_watchlist(max_workers=3)