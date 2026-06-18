import pandas as pd
import numpy as np
import akshare as ak
import time
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import pickle

# ================= 配置 =================
CACHE_DIR = "stock_cache"
WATCHLIST_FILE = "watchlist.csv"
CACHE_INDEX_FILE = os.path.join(CACHE_DIR, "cache_index.pkl")

# 创建缓存目录
if not os.path.exists(CACHE_DIR):
    os.makedirs(CACHE_DIR)

# ================= 策略参数配置（可优化） =================
class StrategyParams:
    """量化策略参数接口"""
    
    # ===== 月线参数 =====
    MONTHLY_MA_SHORT = 5      # 月线短期均线周期
    MONTHLY_MA_LONG = 10      # 月线长期均线周期
    
    # ===== 周线参数 =====
    WEEKLY_MA_SHORT = 5       # 周线短期均线周期
    WEEKLY_MA_LONG = 10       # 周线长期均线周期
    
    # ===== 日线参数 =====
    DAILY_MA_SHORT = 5        # 日线短期均线周期
    DAILY_MA_LONG = 20        # 日线长期均线周期
    
    # ===== MACD参数 =====
    MACD_FAST = 12            # MACD快线
    MACD_SLOW = 26            # MACD慢线
    MACD_SIGNAL = 9           # MACD信号线
    
    # ===== 一买逻辑参数 =====
    BUY1_RECENT_BARS = 5      # 底背驰参考周期
    BUY1_PRICE_NEW_LOW = True # 价格创近期新低
    BUY1_MACD_CONDITION = True # MACD底背驰条件
    
    # ===== 二买逻辑参数 =====
    BUY2_CONSOLIDATION_BARS = 10  # 盘整周期
    BUY2_MIN_VOLUME_RATIO = 0.8   # 缩量比例（相对平均）
    
    # ===== 三买逻辑参数 =====
    BUY3_PULLBACK_RATIO = 0.5     # 回踩深度比例
    
    # ===== ATR止损参数 =====
    ATR_PERIOD = 14           # ATR周期
    ATR_STOP_MULTIPLIER = 2.0 # ATR止损倍数
    
    # ===== 时间范围 =====
    START_DATE = "20250601"
    END_DATE = "20260616"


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

def load_cached_data(symbol):
    """从缓存加载数据，如果缓存过期则返回None"""
    cache_index = load_cache_index()
    
    if symbol in cache_index:
        cache_info = cache_index[symbol]
        cache_file = cache_info.get('file')
        cache_date = cache_info.get('date')
        
        if os.path.exists(cache_file) and cache_date == datetime.now().strftime("%Y-%m-%d"):
            try:
                df = pd.read_csv(cache_file)
                print(f"✓ {symbol} 从缓存加载")
                return df
            except:
                pass
    return None

def save_cached_data(symbol, df):
    """保存数据到缓存"""
    cache_file = get_cache_filename(symbol)
    df.to_csv(cache_file, index=False)
    
    cache_index = load_cache_index()
    cache_index[symbol] = {
        'file': cache_file,
        'date': datetime.now().strftime("%Y-%m-%d"),
        'rows': len(df)
    }
    save_cache_index(cache_index)
    print(f"✓ {symbol} 已缓存 ({len(df)} 行)")


# ================= 指标计算函数 =================
class Indicators:
    """技术指标计算类"""
    
    @staticmethod
    def calculate_ma(series, period):
        """计算简单移动平均线"""
        return series.rolling(window=period).mean()
    
    @staticmethod
    def calculate_macd(series, fast=12, slow=26, signal=9):
        """计算MACD指标"""
        ema_fast = series.ewm(span=fast, adjust=False).mean()
        ema_slow = series.ewm(span=slow, adjust=False).mean()
        dif = ema_fast - ema_slow
        dea = dif.ewm(span=signal, adjust=False).mean()
        macd = 2 * (dif - dea)
        return dif, dea, macd
    
    @staticmethod
    def calculate_atr(high, low, close, period=14):
        """计算ATR（真实波幅）"""
        tr1 = high - low
        tr2 = abs(high - close.shift(1))
        tr3 = abs(low - close.shift(1))
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = tr.rolling(window=period).mean()
        return atr
    
    @staticmethod
    def calculate_volume_ma(volume, period=20):
        """计算成交量均线"""
        return volume.rolling(window=period).mean()


# ================= 数据获取和处理 =================
def fetch_daily_data(symbol):
    """获取日线数据"""
    df = load_cached_data(symbol)
    if df is None:
        df = ak.stock_zh_a_daily(symbol=symbol, start_date=StrategyParams.START_DATE, 
                                 end_date=StrategyParams.END_DATE)
        if df is None or df.empty:
            return None
        save_cached_data(symbol, df)
    
    # 重命名列
    if '开盘' in df.columns:
        df = df.rename(columns={
            '开盘': 'open', '最高': 'high', '最低': 'low',
            '收盘': 'close', '成交量': 'volume', '日期': 'date'
        })
    
    df = df.sort_values('date').reset_index(drop=True)
    return df

def convert_to_weekly(df):
    """将日线数据转换为周线"""
    df['date'] = pd.to_datetime(df['date'])
    df.set_index('date', inplace=True)
    
    weekly = df.resample('W').agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    })
    
    weekly = weekly.reset_index()
    weekly = weekly[weekly['close'].notna()].reset_index(drop=True)
    return weekly

def convert_to_monthly(df):
    """将日线数据转换为月线"""
    df['date'] = pd.to_datetime(df['date'])
    df.set_index('date', inplace=True)
    
    monthly = df.resample('M').agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    })
    
    monthly = monthly.reset_index()
    monthly = monthly[monthly['close'].notna()].reset_index(drop=True)
    return monthly


# ================= 趋势过滤 =================
def check_monthly_uptrend(df_monthly):
    """检查月线是否处于多头趋势"""
    if len(df_monthly) < StrategyParams.MONTHLY_MA_LONG:
        return False, None
    
    df_monthly['ma_short'] = Indicators.calculate_ma(df_monthly['close'], 
                                                      StrategyParams.MONTHLY_MA_SHORT)
    df_monthly['ma_long'] = Indicators.calculate_ma(df_monthly['close'], 
                                                     StrategyParams.MONTHLY_MA_LONG)
    
    last_ma_short = df_monthly['ma_short'].iloc[-1]
    last_ma_long = df_monthly['ma_long'].iloc[-1]
    last_close = df_monthly['close'].iloc[-1]
    
    # 多头条件：短期均线 > 长期均线，且价格 > 均线
    is_uptrend = (last_ma_short > last_ma_long) and (last_close > last_ma_short)
    
    return is_uptrend, {
        'ma_short': last_ma_short,
        'ma_long': last_ma_long,
        'close': last_close
    }

def check_weekly_uptrend(df_weekly):
    """检查周线是否处于多头趋势"""
    if len(df_weekly) < StrategyParams.WEEKLY_MA_LONG:
        return False, None
    
    df_weekly['ma_short'] = Indicators.calculate_ma(df_weekly['close'], 
                                                     StrategyParams.WEEKLY_MA_SHORT)
    df_weekly['ma_long'] = Indicators.calculate_ma(df_weekly['close'], 
                                                    StrategyParams.WEEKLY_MA_LONG)
    
    last_ma_short = df_weekly['ma_short'].iloc[-1]
    last_ma_long = df_weekly['ma_long'].iloc[-1]
    last_close = df_weekly['close'].iloc[-1]
    
    # 多头条件：短期均线 > 长期均线，且价格 > 均线
    is_uptrend = (last_ma_short > last_ma_long) and (last_close > last_ma_short)
    
    return is_uptrend, {
        'ma_short': last_ma_short,
        'ma_long': last_ma_long,
        'close': last_close
    }


# ================= 一买信号逻辑 =================
def check_buy1_signal(df):
    """
    一买信号：日线下跌趋势中的MACD底背驰 + 价格企稳
    条件：
    1. 处于下跌趋势（短期均线 < 长期均线）
    2. 价格创近期新低
    3. MACD处于负值但高于近期最低点（底背驰）
    4. 当前为红线（收盘 > 开盘）
    """
    if len(df) < max(StrategyParams.DAILY_MA_LONG, StrategyParams.BUY1_RECENT_BARS + 5):
        return False, None, None
    
    # 计算指标
    df['ma_short'] = Indicators.calculate_ma(df['close'], StrategyParams.DAILY_MA_SHORT)
    df['ma_long'] = Indicators.calculate_ma(df['close'], StrategyParams.DAILY_MA_LONG)
    df['dif'], df['dea'], df['macd'] = Indicators.calculate_macd(
        df['close'],
        StrategyParams.MACD_FAST,
        StrategyParams.MACD_SLOW,
        StrategyParams.MACD_SIGNAL
    )
    
    signal_found = False
    signal_date = None
    signal_price = None
    
    # 从第20根K线开始检查
    for i in range(max(20, StrategyParams.DAILY_MA_LONG), len(df)):
        # 条件1：处于下跌趋势
        is_downtrend = df['ma_short'].iloc[i] < df['ma_long'].iloc[i]
        
        if not is_downtrend:
            continue
        
        # 条件2：价格创近期新低
        recent_low = df['low'].iloc[i - StrategyParams.BUY1_RECENT_BARS:i].min()
        price_new_low = df['low'].iloc[i] < recent_low
        
        if not price_new_low:
            continue
        
        # 条件3：MACD底背驰
        recent_min_macd = df['macd'].iloc[i - StrategyParams.BUY1_RECENT_BARS:i].min()
        macd_divergence = (df['macd'].iloc[i] > recent_min_macd) and (df['macd'].iloc[i] < 0)
        
        if not macd_divergence:
            continue
        
        # 条件4：当前为红线（价格企稳）
        is_red_line = df['close'].iloc[i] > df['open'].iloc[i]
        
        if is_red_line:
            signal_found = True
            signal_date = str(df['date'].iloc[i])
            signal_price = df['close'].iloc[i]
            break
    
    return signal_found, signal_date, signal_price


# ================= 二买信号逻辑 =================
def check_buy2_signal(df, is_monthly_uptrend, is_weekly_uptrend):
    """
    二买信号：在月周线多头背景下，突破盘整后的缩量回踩，不破支撑
    条件：
    1. 月周线处于多头
    2. 识别盘整区间
    3. 突破盘整上轨
    4. 回踩时成交量萎缩
    5. 不破盘整下轨（支撑）
    """
    if not (is_monthly_uptrend and is_weekly_uptrend):
        return False, None, None
    
    if len(df) < StrategyParams.BUY2_CONSOLIDATION_BARS + 10:
        return False, None, None
    
    # 计算成交量均线
    df['volume_ma'] = Indicators.calculate_volume_ma(df['volume'], period=20)
    
    signal_found = False
    signal_date = None
    signal_price = None
    
    # 从后向前检查
    for i in range(len(df) - 1, StrategyParams.BUY2_CONSOLIDATION_BARS + 5, -1):
        # 识别盘整区间
        consolidation_high = df['high'].iloc[i - StrategyParams.BUY2_CONSOLIDATION_BARS:i].max()
        consolidation_low = df['low'].iloc[i - StrategyParams.BUY2_CONSOLIDATION_BARS:i].min()
        
        # 当前价格高于盘整区间（已突破）
        if df['close'].iloc[i] <= consolidation_high:
            continue
        
        # 近期出现回踩
        if i >= 5:
            recent_low = df['low'].iloc[i - 5:i].min()
            
            # 回踩接近或触及支撑
            if recent_low >= consolidation_low * 0.98:
                # 检查缩量条件
                recent_volume = df['volume'].iloc[i]
                avg_volume = df['volume_ma'].iloc[i]
                
                if recent_volume < avg_volume * StrategyParams.BUY2_MIN_VOLUME_RATIO:
                    signal_found = True
                    signal_date = str(df['date'].iloc[i])
                    signal_price = df['close'].iloc[i]
                    break
    
    return signal_found, signal_date, signal_price


# ================= 三买信号逻辑 =================
def check_buy3_signal(df, is_monthly_uptrend, is_weekly_uptrend):
    """
    三买信号：在月周线多头背景下，上升中继的小回踩，不破近期低点
    条件：
    1. 月周线处于多头
    2. 处于上升趋势（短期均线 > 长期均线）
    3. 识别上升中途的小回踩
    4. 回踩深度不超过前期涨幅的50%
    5. 不破近期低点支撑
    """
    if not (is_monthly_uptrend and is_weekly_uptrend):
        return False, None, None
    
    if len(df) < StrategyParams.DAILY_MA_LONG + 10:
        return False, None, None
    
    # 计算均线
    df['ma_short'] = Indicators.calculate_ma(df['close'], StrategyParams.DAILY_MA_SHORT)
    df['ma_long'] = Indicators.calculate_ma(df['close'], StrategyParams.DAILY_MA_LONG)
    
    signal_found = False
    signal_date = None
    signal_price = None
    
    # 从后向前检查
    for i in range(len(df) - 1, StrategyParams.DAILY_MA_LONG + 5, -1):
        # 条件1：处于上升趋势
        is_uptrend = df['ma_short'].iloc[i] > df['ma_long'].iloc[i]
        
        if not is_uptrend:
            continue
        
        # 条件2：近期内出现小回踩
        if i >= 10:
            recent_high = df['high'].iloc[i - 10:i].max()
            recent_low = df['low'].iloc[i - 10:i].min()
            current_price = df['close'].iloc[i]
            
            # 计算回踩深度比例
            pullback_depth = (recent_high - current_price) / (recent_high - recent_low + 1e-8)
            
            # 条件3：回踩深度不超过50%
            if pullback_depth > StrategyParams.BUY3_PULLBACK_RATIO:
                continue
            
            # 条件4：不破近期低点
            if current_price > recent_low * 0.99:
                signal_found = True
                signal_date = str(df['date'].iloc[i])
                signal_price = current_price
                break
    
    return signal_found, signal_date, signal_price


# ================= 综合信号检查 =================
def check_all_signals(symbol):
    """
    检查单只股票的全部买点信号
    返回：(有信号, 日期, 价格, 信号类型)
    """
    try:
        # 获取日线数据
        df_daily = fetch_daily_data(symbol)
        if df_daily is None:
            return False, None, None, None, None
        
        # 转换为周线和月线
        df_weekly = convert_to_weekly(df_daily)
        df_monthly = convert_to_monthly(df_daily)
        
        # 检查月周线趋势
        is_monthly_uptrend, monthly_info = check_monthly_uptrend(df_monthly)
        is_weekly_uptrend, weekly_info = check_weekly_uptrend(df_weekly)
        
        # 检查一买信号（不需要趋势过滤）
        buy1_found, buy1_date, buy1_price = check_buy1_signal(df_daily)
        if buy1_found:
            return True, buy1_date, buy1_price, "一买", {
                'monthly_trend': is_monthly_uptrend,
                'weekly_trend': is_weekly_uptrend
            }
        
        # 检查二买信号（需要月周线多头）
        buy2_found, buy2_date, buy2_price = check_buy2_signal(
            df_daily, is_monthly_uptrend, is_weekly_uptrend
        )
        if buy2_found:
            return True, buy2_date, buy2_price, "二买", {
                'monthly_trend': is_monthly_uptrend,
                'weekly_trend': is_weekly_uptrend
            }
        
        # 检查三买信号（需要月周线多头）
        buy3_found, buy3_date, buy3_price = check_buy3_signal(
            df_daily, is_monthly_uptrend, is_weekly_uptrend
        )
        if buy3_found:
            return True, buy3_date, buy3_price, "三买", {
                'monthly_trend': is_monthly_uptrend,
                'weekly_trend': is_weekly_uptrend
            }
        
        return False, None, None, None, None
        
    except Exception as e:
        print(f"  ✗ {symbol} 处理失败: {str(e)[:50]}")
        return False, None, None, None, None


# ================= 单个股票分析 =================
def analyze_single_stock(symbol, name):
    """分析单个股票，返回结果"""
    has_signal, date, price, signal_type, details = check_all_signals(symbol)
    return {
        'symbol': symbol,
        'name': name,
        'has_signal': has_signal,
        'date': date,
        'price': price,
        'signal_type': signal_type,
        'details': details
    }


# ================= 主程序 =================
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
    print(f"策略配置：月MA({StrategyParams.MONTHLY_MA_SHORT}/{StrategyParams.MONTHLY_MA_LONG}), "
          f"周MA({StrategyParams.WEEKLY_MA_SHORT}/{StrategyParams.WEEKLY_MA_LONG}), "
          f"日MA({StrategyParams.DAILY_MA_SHORT}/{StrategyParams.DAILY_MA_LONG})\n")
    
    found_stocks = {
        '一买': [],
        '二买': [],
        '三买': []
    }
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
                
                if result['has_signal']:
                    signal_type = result['signal_type']
                    print(f" ✅ 发现{signal_type}信号！({result['date']}) 价格: {result['price']:.2f}")
                    found_stocks[signal_type].append(result)
                else:
                    print(" ⏭️  无信号")
                    
            except Exception as e:
                print(f"[{completed}/{len(stocks_to_analyze)}] {name} 错误: {str(e)[:30]}")
    
    elapsed = time.time() - start_time
    
    # 总结
    print("\n" + "="*70)
    print(f"📈 扫描完成！耗时: {elapsed:.1f} 秒")
    
    total_found = sum(len(stocks) for stocks in found_stocks.values())
    print(f"共发现 {total_found} 只符合条件的股票")
    
    for signal_type in ['一买', '二买', '三买']:
        if found_stocks[signal_type]:
            print(f"\n🎯 {signal_type}信号 ({len(found_stocks[signal_type])} 只):")
            for stock in found_stocks[signal_type]:
                print(f"  • {stock['name']} ({stock['symbol']}) - {stock['date']} @ {stock['price']:.2f}元")
    
    # 保存结果到文件
    if total_found > 0:
        all_results = []
        for signal_type in ['一买', '二买', '三买']:
            for stock in found_stocks[signal_type]:
                all_results.append({
                    'symbol': stock['symbol'],
                    'name': stock['name'],
                    'signal_type': stock['signal_type'],
                    'signal_date': stock['date'],
                    'signal_price': stock['price']
                })
        
        results_df = pd.DataFrame(all_results)
        results_df.to_csv('scan_results.csv', index=False)
        print(f"\n✓ 结果已保存到 scan_results.csv")
    
    print(f"✓ 缓存已保存到 {CACHE_DIR}/ 目录")
    print("  下次运行将直接使用缓存，无需重新下载\n")


# ================= 执行 =================
if __name__ == "__main__":
    run_market_scan_from_watchlist(max_workers=3)
