import MetaTrader5 as mt5
import gspread
import pandas as pd
import time
from datetime import datetime, timedelta
from google.oauth2.service_account import Credentials
import pytz
import sys
import json
import os

class MT5SheetsExporter:
    def __init__(self):
        self.terminals = {
            "FUSION_CAD_356245": r"C:\Program Files\Fusion Markets MetaTrader 5\terminal64.exe",
            # "FUSION_USD_364865": r"C:\Program Files\Fusion Markets MetaTrader 5\terminal64.exe"
        }
        self.credentials_file = r"C:\Users\user\Downloads\MT5 Python Script\credentials.json"
        self.ist = pytz.timezone('Asia/Kolkata')
        self.spreadsheet_id = "1-knQVUxm9yBjX1cxE7eKzjZt37nqy1FeS3EPpJTN6cA"
        self.is_running = True
        self.next_update_time = None
        
        # Persistent data storage
        self.data_file = "mt5_data.json"
        self.load_persistent_data()
    
    def load_persistent_data(self):
        """Load persistent data from file to maintain drawdown history"""
        try:
            if os.path.exists(self.data_file):
                with open(self.data_file, 'r') as f:
                    data = json.load(f)
                    self.initial_balance = data.get('initial_balance', {})
                    self.trade_history = data.get('trade_history', {})
                    self.instrument_history = data.get('instrument_history', {})
                    self.account_drawdown_history = data.get('account_drawdown_history', {})
                print("✅ Loaded persistent data")
            else:
                self.initial_balance = {}
                self.trade_history = {}
                self.instrument_history = {}
                self.account_drawdown_history = {}
                print("✅ Created new persistent data store")
        except Exception as e:
            print(f"❌ Error loading persistent data: {e}")
            self.initial_balance = {}
            self.trade_history = {}
            self.instrument_history = {}
            self.account_drawdown_history = {}
    
    def save_persistent_data(self):
        """Save persistent data to file"""
        try:
            data = {
                'initial_balance': self.initial_balance,
                'trade_history': self.trade_history,
                'instrument_history': self.instrument_history,
                'account_drawdown_history': self.account_drawdown_history
            }
            with open(self.data_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"❌ Error saving persistent data: {e}")
    
    def to_ist(self, dt):
        """Convert MT5 time to IST - WORKING VERSION"""
        try:
            if isinstance(dt, (int, float)):
                utc_time = datetime.utcfromtimestamp(dt)
                utc_time = pytz.utc.localize(utc_time)
                ist_time = utc_time.astimezone(self.ist)
                return ist_time
            else:
                if dt.tzinfo is None:
                    dt = pytz.utc.localize(dt)
                return dt.astimezone(self.ist)
                
        except Exception as e:
            print(f"❌ Time conversion error: {e}")
            return datetime.now(self.ist)
    
    def format_duration(self, seconds):
        """Format duration in seconds to readable format"""
        if seconds < 0:
            return "00:00:00"
        
        days = seconds // (24 * 3600)
        hours = (seconds % (24 * 3600)) // 3600
        minutes = (seconds % 3600) // 60
        seconds = seconds % 60
        
        if days > 0:
            return f"{int(days)}d {int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}"
        else:
            return f"{int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}"
    
    def setup_google_sheets(self):
        """Setup Google Sheets connection"""
        try:
            scope = ["https://www.googleapis.com/auth/spreadsheets"]
            creds = Credentials.from_service_account_file(self.credentials_file, scopes=scope)
            gc = gspread.authorize(creds)
            spreadsheet = gc.open_by_key(self.spreadsheet_id)
            print(f"✅ Connected to Google Sheets")
            return spreadsheet
        except Exception as e:
            print(f"❌ Google Sheets setup failed: {e}")
            return None
    
    def create_sheet(self, spreadsheet, sheet_name):
        """Create a new sheet in the spreadsheet"""
        try:
            worksheet = spreadsheet.add_worksheet(title=sheet_name, rows=1000, cols=26)
            print(f"   ✅ Created new sheet: {sheet_name}")
            return worksheet
        except Exception as e:
            print(f"   ⚠️ Error creating sheet {sheet_name}: {e}")
            return None
    
    def get_all_sheets(self, spreadsheet, terminal_name):
        """Get all existing sheets for this terminal, create if missing"""
        sheets = {}
        
        try:
            # Get summary sheet
            summary_sheet_name = f"{terminal_name}_Summary"
            try:
                sheets['summary'] = spreadsheet.worksheet(summary_sheet_name)
                print(f"   ✅ Found summary sheet: {summary_sheet_name}")
            except gspread.WorksheetNotFound:
                print(f"   📝 Summary sheet not found: {summary_sheet_name}, creating...")
                sheets['summary'] = self.create_sheet(spreadsheet, summary_sheet_name)
            
            # Get all worksheets and find instrument sheets for this terminal
            all_worksheets = spreadsheet.worksheets()
            terminal_prefix = f"{terminal_name}_"
            
            for worksheet in all_worksheets:
                sheet_title = worksheet.title
                if sheet_title.startswith(terminal_prefix) and sheet_title != summary_sheet_name:
                    # Extract instrument name (everything after terminal name and underscore)
                    instrument = sheet_title[len(terminal_prefix):]
                    sheets[instrument] = worksheet
                    print(f"   ✅ Found instrument sheet: {sheet_title}")
            
            print(f"   📊 Total sheets found: {len(sheets)} (1 summary + {len(sheets)-1} instruments)")
            return sheets
            
        except Exception as e:
            print(f"❌ Error getting sheets for {terminal_name}: {e}")
            return {}
    
    def initialize_mt5(self, path, terminal_name):
        """Initialize MT5 connection"""
        if not mt5.initialize(path=path):
            print(f"❌ {terminal_name} initialization failed: {mt5.last_error()}")
            return False
        return True
    
    def initialize_account_data(self, terminal_name, initial_balance):
        """Initialize account data for drawdown calculations"""
        if terminal_name not in self.initial_balance:
            self.initial_balance[terminal_name] = initial_balance
            self.account_drawdown_history[terminal_name] = {
                'max_account_drawdown': 0.0,
                'current_account_drawdown': 0.0,
                'lowest_equity': initial_balance
            }
    
    def calculate_account_drawdown(self, terminal_name, current_equity):
        """Calculate account drawdown based on INITIAL CAPITAL - PERSISTENT"""
        if terminal_name not in self.initial_balance:
            return 0.0, 0.0, current_equity
        
        initial_capital = self.initial_balance[terminal_name]
        history = self.account_drawdown_history[terminal_name]
        
        # Calculate current drawdown from INITIAL CAPITAL
        if initial_capital > 0:
            current_drawdown = ((initial_capital - current_equity) / initial_capital) * 100
        else:
            current_drawdown = 0.0
        
        # Update lowest equity
        if current_equity < history['lowest_equity']:
            history['lowest_equity'] = current_equity
        
        # Update max drawdown if current is worse - PERSISTENT
        if current_drawdown > history['max_account_drawdown']:
            history['max_account_drawdown'] = current_drawdown
        
        history['current_account_drawdown'] = current_drawdown
        
        return current_drawdown, history['max_account_drawdown'], history['lowest_equity']
    
    def calculate_trade_drawdown(self, ticket, current_profit, terminal_name, initial_balance):
        """Calculate individual trade drawdown based on INITIAL CAPITAL - PERSISTENT"""
        trade_key = f"{terminal_name}_{ticket}"
        
        if trade_key not in self.trade_history:
            self.trade_history[trade_key] = {
                'max_trade_drawdown': 0.0,
                'current_trade_drawdown': 0.0
            }
        
        history = self.trade_history[trade_key]
        
        # Calculate trade drawdown as percentage of INITIAL CAPITAL
        if initial_balance > 0:
            if current_profit < 0:
                current_drawdown = (abs(current_profit) / initial_balance) * 100
            else:
                current_drawdown = 0.0
        else:
            current_drawdown = 0.0
        
        # Update max drawdown - PERSISTENT
        if current_drawdown > history['max_trade_drawdown']:
            history['max_trade_drawdown'] = current_drawdown
        
        history['current_trade_drawdown'] = current_drawdown
        
        return current_drawdown, history['max_trade_drawdown']
    
    def calculate_instrument_drawdown(self, terminal_name, symbol, total_profit, initial_balance):
        """Calculate instrument drawdown based on INITIAL CAPITAL - PERSISTENT"""
        instrument_key = f"{terminal_name}_{symbol}"
        
        if instrument_key not in self.instrument_history:
            self.instrument_history[instrument_key] = {
                'max_instrument_drawdown': 0.0,
                'current_instrument_drawdown': 0.0
            }
        
        history = self.instrument_history[instrument_key]
        
        # Calculate instrument drawdown as percentage of INITIAL CAPITAL
        if initial_balance > 0:
            if total_profit < 0:
                current_drawdown = (abs(total_profit) / initial_balance) * 100
            else:
                current_drawdown = 0.0
        else:
            current_drawdown = 0.0
        
        # Update max drawdown - PERSISTENT
        if current_drawdown > history['max_instrument_drawdown']:
            history['max_instrument_drawdown'] = current_drawdown
        
        history['current_instrument_drawdown'] = current_drawdown
        
        return current_drawdown, history['max_instrument_drawdown']
    
    def safe_sheet_update(self, worksheet, data, sheet_name):
        """Safely update a sheet with comprehensive error handling"""
        try:
            print(f"   📝 Updating {sheet_name}...")
            
            # Clear the sheet first
            worksheet.clear()
            
            # Update data in chunks to avoid API limits
            chunk_size = 100
            for i in range(0, len(data), chunk_size):
                chunk = data[i:i + chunk_size]
                range_start = f"A{i+1}"
                worksheet.update(range_start, chunk)
            
            print(f"   ✅ Data updated for {sheet_name}")
            return True
            
        except gspread.exceptions.APIError as e:
            if "Quota exceeded" in str(e):
                print(f"   ⚠️ API quota exceeded for {sheet_name}, waiting...")
                time.sleep(120)  # Wait 2 minutes
                return self.safe_sheet_update(worksheet, data, sheet_name)
            else:
                print(f"   ❌ API error updating {sheet_name}: {e}")
                return False
        except Exception as e:
            print(f"   ❌ Error updating {sheet_name}: {e}")
            return False
    
    def apply_simple_formatting(self, worksheet):
        """Apply only basic right alignment - NO BORDERS"""
        try:
            # Apply right alignment to all cells (single API call)
            worksheet.format("A:Z", {"horizontalAlignment": "RIGHT"})
            print(f"   ✅ Simple formatting applied (right alignment only)")
            return True
        except Exception as e:
            print(f"   ⚠️ Simple formatting failed: {e}")
            return True  # Continue even if formatting fails
    
    def update_single_sheet(self, worksheet, sheet_type, terminal_name, instrument=None, next_update_in=None):
        """Update a single sheet with comprehensive error handling"""
        try:
            if sheet_type == 'summary':
                data = self.get_account_summary_data(terminal_name, next_update_in)
                sheet_name = f"{terminal_name}_Summary"
            else:
                data = self.get_instrument_data(terminal_name, instrument, next_update_in)
                sheet_name = f"{terminal_name}_{instrument}"
            
            if not data:
                print(f"   ⚠️ No data for {sheet_name}")
                return False
            
            # Update data
            if not self.safe_sheet_update(worksheet, data, sheet_name):
                return False
            
            # Apply simple formatting (right alignment only, NO BORDERS)
            self.apply_simple_formatting(worksheet)
            
            print(f"   ✅ Successfully updated {sheet_name}")
            return True
            
        except Exception as e:
            print(f"   ❌ Failed to update {sheet_name}: {e}")
            return False
    
    def get_daily_pnl_summary(self, terminal_name):
        """Get daily PNL summary for Table 4"""
        if not self.initialize_mt5(self.terminals[terminal_name], terminal_name):
            return []
        
        try:
            # Get closed trades for all instruments
            from_time = datetime(2020, 1, 1).timestamp()
            deals = mt5.history_deals_get(from_time, datetime.now().timestamp())
            
            if not deals:
                return []
            
            # Group by date
            daily_pnl = {}
            
            for deal in deals:
                if deal.entry == 1:  # Closing deal
                    # Convert to IST
                    close_time_ist = self.to_ist(deal.time)
                    date_key = close_time_ist.strftime('%Y-%m-%d')
                    date_display = close_time_ist.strftime('%d %b %Y')
                    
                    # Initialize date if not exists
                    if date_key not in daily_pnl:
                        daily_pnl[date_key] = {
                            'date_display': date_display,
                            'total_pnl': 0,
                            'trade_count': 0
                        }
                    
                    # Add to daily total
                    daily_pnl[date_key]['total_pnl'] += deal.profit
                    daily_pnl[date_key]['trade_count'] += 1
            
            # Sort dates in descending order
            sorted_dates = sorted(daily_pnl.keys(), reverse=True)
            
            # Prepare data for display
            all_data = []
            
            if sorted_dates:
                all_data.append(['Date', 'Total Trades', 'Daily PNL'])
                
                for date_key in sorted_dates:
                    date_data = daily_pnl[date_key]
                    all_data.append([
                        date_data['date_display'],
                        date_data['trade_count'],
                        date_data['total_pnl']  # Raw number
                    ])
                
                # Grand total
                grand_total_pnl = sum(date_data['total_pnl'] for date_data in daily_pnl.values())
                grand_total_trades = sum(date_data['trade_count'] for date_data in daily_pnl.values())
                
                all_data.append(['TOTAL', grand_total_trades, grand_total_pnl])
            
            return all_data
            
        except Exception as e:
            print(f"❌ Error getting daily PNL summary for {terminal_name}: {e}")
            return []
        finally:
            mt5.shutdown()
    
    def get_account_summary_data(self, terminal_name, next_update_in=None):
        """Get comprehensive account summary data with 4 TABLES and BLANK ROWS - NO BORDERS"""
        if not self.initialize_mt5(self.terminals[terminal_name], terminal_name):
            return []
        
        try:
            account_info = mt5.account_info()
            positions = mt5.positions_get()
            current_ist = datetime.now(self.ist)
            
            if not account_info:
                return []
            
            # Initialize account data if first time
            if terminal_name not in self.initial_balance:
                self.initialize_account_data(terminal_name, account_info.balance)
            
            current_equity = account_info.equity
            current_balance = account_info.balance
            initial_balance = self.initial_balance.get(terminal_name, current_balance)
            
            # Calculate account drawdown
            current_account_drawdown, max_account_drawdown, lowest_equity = self.calculate_account_drawdown(terminal_name, current_equity)
            
            # Get open trades data and calculate live PNL
            open_trades = []
            total_open_profit = 0
            total_open_trades = 0
            
            if positions:
                for pos in positions:
                    # Get current price
                    tick = mt5.symbol_info_tick(pos.symbol)
                    current_price = tick.ask if pos.type == 0 else tick.bid if tick else pos.price_open
                    
                    # Convert to IST
                    open_time_ist = self.to_ist(pos.time)
                    duration_seconds = (current_ist - open_time_ist).total_seconds()
                    
                    # Calculate individual trade drawdown
                    current_trade_drawdown, max_trade_drawdown = self.calculate_trade_drawdown(
                        pos.ticket, pos.profit, terminal_name, initial_balance
                    )
                    
                    open_trades.append({
                        'symbol': pos.symbol,
                        'type': 'BUY' if pos.type == 0 else 'SELL',
                        'volume': pos.volume,
                        'open_price': pos.price_open,
                        'current_price': current_price,
                        'profit': pos.profit,  # Raw profit value
                        'current_trade_drawdown': current_trade_drawdown,
                        'max_trade_drawdown': max_trade_drawdown,
                        'open_time': open_time_ist,
                        'duration': duration_seconds
                    })
                    
                    total_open_profit += pos.profit
                    total_open_trades += 1
            
            # Calculate live PNL (Equity - Balance)
            live_pnl = current_equity - current_balance
            
            # Get closed trades summary by instrument
            from_time = datetime(2020, 1, 1).timestamp()
            deals = mt5.history_deals_get(from_time, datetime.now().timestamp())
            closed_trades_summary = {}
            total_closed_profit = 0
            
            if deals:
                for deal in deals:
                    if deal.entry == 1:  # Closing deal
                        symbol = deal.symbol
                        if symbol not in closed_trades_summary:
                            closed_trades_summary[symbol] = {
                                'total_profit': 0,
                                'trade_count': 0,
                                'winning_trades': 0,
                                'losing_trades': 0
                            }
                        
                        closed_trades_summary[symbol]['total_profit'] += deal.profit
                        closed_trades_summary[symbol]['trade_count'] += 1
                        total_closed_profit += deal.profit
                        
                        if deal.profit > 0:
                            closed_trades_summary[symbol]['winning_trades'] += 1
                        else:
                            closed_trades_summary[symbol]['losing_trades'] += 1
            
            # Get daily PNL data for Table 4
            daily_pnl_data = self.get_daily_pnl_summary(terminal_name)
            
            # Prepare summary data with 4 TABLES and BLANK ROWS - NO BORDERS
            all_data = []
            
            # Header
            update_info = f"Last Updated: {current_ist.strftime('%Y-%m-%d %H:%M:%S %Z')} (IST)"
            if next_update_in is not None:
                update_info += f" | Next update in: {next_update_in}"
                
            all_data.append([f"ACCOUNT SUMMARY - {terminal_name}"])
            all_data.append([update_info])
            all_data.append([''])  # Blank row
            
            # TABLE 1: Account Summary - WITH LIVE PNL
            all_data.append(['💰 ACCOUNT SUMMARY'])
            all_data.append(['Balance', 'Equity', 'Initial Capital', 'Free Margin', 'Margin Used', 'Live PNL', 'Current DD', 'Max DD'])
            all_data.append([
                current_balance,        # Raw number
                current_equity,         # Raw number
                initial_balance,        # Raw number
                account_info.margin_free, # Raw number
                account_info.margin,    # Raw number
                live_pnl,               # Live PNL (raw number)
                f"{current_account_drawdown:.2f}%",  # Keep as percentage
                f"{max_account_drawdown:.2f}%"       # Keep as percentage
            ])
            
            all_data.append([''])  # Blank row between tables
            all_data.append([''])  # Extra blank row
            
            # TABLE 2: Open Trades Detail Summary
            all_data.append(['📈 OPEN TRADES DETAIL SUMMARY'])
            all_data.append(['Instrument', 'Type', 'Lots', 'Open Price', 'Current Price', 'PNL', 'Current DD', 'Max DD', 'Open Time', 'Duration'])
            
            for trade in open_trades:
                all_data.append([
                    trade['symbol'],
                    trade['type'],
                    trade['volume'],
                    trade['open_price'],  # Raw number
                    trade['current_price'], # Raw number
                    trade['profit'],      # Raw number
                    f"{trade['current_trade_drawdown']:.2f}%",  # Keep as percentage
                    f"{trade['max_trade_drawdown']:.2f}%",      # Keep as percentage
                    trade['open_time'].strftime('%Y-%m-%d %H:%M:%S'),
                    self.format_duration(trade['duration'])
                ])
            
            if not open_trades:
                all_data.append(['No open positions', '', '', '', '', '', '', '', '', ''])
            
            all_data.append([''])  # Blank row between tables
            all_data.append([''])  # Extra blank row
            
            # TABLE 3: Instrument-wise Closed Trades Summary
            all_data.append(['📋 INSTRUMENT-WISE CLOSED TRADES SUMMARY'])
            all_data.append(['Instrument', 'Total Trades', 'Winning', 'Losing', 'Win Rate', 'Total PNL', 'Avg PNL'])
            
            for symbol in sorted(closed_trades_summary.keys()):
                summary = closed_trades_summary[symbol]
                win_rate = (summary['winning_trades'] / summary['trade_count'] * 100) if summary['trade_count'] > 0 else 0
                avg_pl = summary['total_profit'] / summary['trade_count'] if summary['trade_count'] > 0 else 0
                
                all_data.append([
                    symbol,
                    summary['trade_count'],
                    summary['winning_trades'],
                    summary['losing_trades'],
                    f"{win_rate:.1f}%",  # Keep as percentage
                    summary['total_profit'], # Raw number
                    avg_pl              # Raw number
                ])
            
            if not closed_trades_summary:
                all_data.append(['No closed trades', '', '', '', '', '', ''])
            
            all_data.append([''])  # Blank row between tables
            all_data.append([''])  # Extra blank row
            
            # TABLE 4: Date-wise PNL Summary
            all_data.append(['📅 DATE-WISE PNL SUMMARY'])
            
            if daily_pnl_data:
                for row in daily_pnl_data:
                    all_data.append(row)
            else:
                all_data.append(['No daily PNL data available'])
            
            return all_data
            
        except Exception as e:
            print(f"❌ Error getting account summary for {terminal_name}: {e}")
            return []
        finally:
            mt5.shutdown()
    
    def get_instrument_data(self, terminal_name, instrument, next_update_in=None):
        """Get detailed data for individual instrument sheet - NO BORDERS"""
        if not self.initialize_mt5(self.terminals[terminal_name], terminal_name):
            return []
        
        try:
            account_info = mt5.account_info()
            current_ist = datetime.now(self.ist)
            
            if not account_info:
                return []
            
            # Initialize account data if first time
            if terminal_name not in self.initial_balance:
                self.initialize_account_data(terminal_name, account_info.balance)
            
            current_equity = account_info.equity
            current_balance = account_info.balance
            initial_balance = self.initial_balance.get(terminal_name, current_balance)
            
            # Get open trades for this instrument
            positions = mt5.positions_get(symbol=instrument)
            open_trades = []
            total_open_profit = 0
            total_open_lots = 0
            
            if positions:
                for pos in positions:
                    if pos.symbol == instrument:
                        # Get current price
                        tick = mt5.symbol_info_tick(pos.symbol)
                        current_price = tick.ask if pos.type == 0 else tick.bid if tick else pos.price_open
                        
                        # Convert to IST
                        open_time_ist = self.to_ist(pos.time)
                        duration_seconds = (current_ist - open_time_ist).total_seconds()
                        
                        # Calculate individual trade drawdown
                        current_trade_drawdown, max_trade_drawdown = self.calculate_trade_drawdown(
                            pos.ticket, pos.profit, terminal_name, initial_balance
                        )
                        
                        open_trades.append({
                            'ticket': pos.ticket,
                            'type': 'BUY' if pos.type == 0 else 'SELL',
                            'volume': pos.volume,
                            'open_price': pos.price_open,
                            'current_price': current_price,
                            'profit': pos.profit,
                            'current_trade_drawdown': current_trade_drawdown,
                            'max_trade_drawdown': max_trade_drawdown,
                            'trade_drawdown_display': f"{current_trade_drawdown:.2f}% / {max_trade_drawdown:.2f}%",  # Keep as percentage
                            'open_time': open_time_ist,
                            'duration': duration_seconds,
                            'duration_display': self.format_duration(duration_seconds)
                        })
                        
                        total_open_profit += pos.profit
                        total_open_lots += pos.volume
            
            # Calculate instrument drawdown for open trades
            current_instr_dd, max_instr_dd = self.calculate_instrument_drawdown(terminal_name, instrument, total_open_profit, initial_balance)
            
            # Get closed trades for this instrument
            from_time = datetime(2020, 1, 1).timestamp()
            deals = mt5.history_deals_get(from_time, datetime.now().timestamp())
            closed_trades = []
            total_closed_profit = 0
            total_closed_trades = 0
            winning_trades = 0
            losing_trades = 0
            
            # Group closed trades by date
            closed_trades_by_date = {}
            
            if deals:
                for deal in deals:
                    if deal.symbol == instrument and deal.entry == 1:  # Closing deal
                        # Find opening deal
                        open_deal = None
                        for d in deals:
                            if d.position_id == deal.position_id and d.entry == 0 and d.symbol == instrument:
                                open_deal = d
                                break
                        
                        # Convert to IST
                        close_time_ist = self.to_ist(deal.time)
                        open_time_ist = self.to_ist(open_deal.time) if open_deal else close_time_ist
                        duration_seconds = (close_time_ist - open_time_ist).total_seconds()
                        
                        # Get date key (YYYY-MM-DD)
                        date_key = close_time_ist.strftime('%Y-%m-%d')
                        date_display = close_time_ist.strftime('%d %b %Y')
                        
                        trade_data = {
                            'type': 'BUY' if deal.type == 0 else 'SELL',
                            'open_price': open_deal.price if open_deal else deal.price,
                            'close_price': deal.price,
                            'lots': deal.volume,
                            'profit': deal.profit,
                            'open_time': open_time_ist,
                            'close_time': close_time_ist,
                            'duration': duration_seconds,
                            'ticket': deal.ticket,
                            'open_time_display': open_time_ist.strftime('%H:%M:%S'),
                            'close_time_display': close_time_ist.strftime('%H:%M:%S')
                        }
                        
                        # Group by date
                        if date_key not in closed_trades_by_date:
                            closed_trades_by_date[date_key] = {
                                'date_display': date_display,
                                'trades': [],
                                'daily_total_profit': 0,
                                'trade_count': 0,
                                'winning_trades': 0,
                                'losing_trades': 0
                            }
                        
                        closed_trades_by_date[date_key]['trades'].append(trade_data)
                        closed_trades_by_date[date_key]['daily_total_profit'] += deal.profit
                        closed_trades_by_date[date_key]['trade_count'] += 1
                        
                        if deal.profit > 0:
                            closed_trades_by_date[date_key]['winning_trades'] += 1
                            winning_trades += 1
                        else:
                            closed_trades_by_date[date_key]['losing_trades'] += 1
                            losing_trades += 1
                        
                        closed_trades.append(trade_data)
                        total_closed_profit += deal.profit
                        total_closed_trades += 1
            
            # Sort dates in descending order (newest first)
            sorted_dates = sorted(closed_trades_by_date.keys(), reverse=True)
            
            # Calculate win rate
            win_rate = (winning_trades / total_closed_trades * 100) if total_closed_trades > 0 else 0
            avg_profit = total_closed_profit / total_closed_trades if total_closed_trades > 0 else 0
            
            # Prepare instrument data - NO BORDERS
            all_data = []
            
            # Header with next update time
            update_info = f"Last Updated: {current_ist.strftime('%Y-%m-%d %H:%M:%S %Z')} (IST)"
            if next_update_in is not None:
                update_info += f" | Next update in: {next_update_in}"
            
            all_data.append([f'{instrument} - {terminal_name}', '', '', '', '', '', '', '', ''])
            all_data.append([update_info, '', '', '', '', '', '', '', ''])
            all_data.append([''])
            
            # Instrument Performance Summary
            all_data.append(['📊 INSTRUMENT PERFORMANCE SUMMARY'])
            all_data.append(['Metric', 'Open Trades', 'Closed Trades', 'Total', 'Current DD', 'Max DD'])
            all_data.append([
                'Trades', 
                len(open_trades),
                total_closed_trades,
                len(open_trades) + total_closed_trades,
                f"{current_instr_dd:.2f}%",  # Keep as percentage
                f"{max_instr_dd:.2f}%"       # Keep as percentage
            ])
            all_data.append([
                'Profit/Loss', 
                total_open_profit,     # Raw number
                total_closed_profit,   # Raw number
                total_open_profit + total_closed_profit, # Raw number
                '', ''
            ])
            all_data.append([
                'Lots', 
                total_open_lots,
                sum(t['lots'] for t in closed_trades),
                total_open_lots + sum(t['lots'] for t in closed_trades),
                '', ''
            ])
            all_data.append([
                'Win Rate', 
                'N/A', 
                f"{win_rate:.1f}%",  # Keep as percentage
                f"{win_rate:.1f}%",  # Keep as percentage
                '', ''
            ])
            all_data.append([
                'Avg Profit', 
                'N/A', 
                avg_profit, # Raw number
                avg_profit, # Raw number
                '', ''
            ])
            all_data.append([
                'Winning/Losing', 
                'N/A', 
                f"{winning_trades}/{losing_trades}", 
                f"{winning_trades}/{losing_trades}",
                '', ''
            ])
            all_data.append([''])
            
            # Open Trades Section
            all_data.append(['🎯 OPEN TRADES'])
            if open_trades:
                all_data.append(['Type', 'Lots', 'Open Price', 'Current Price', 'PNL', 'Trade DD%', 'Open Time (IST)', 'Duration'])
                for trade in open_trades:
                    all_data.append([
                        trade['type'],
                        trade['volume'],
                        trade['open_price'],  # Raw number
                        trade['current_price'], # Raw number
                        trade['profit'],      # Raw number
                        trade['trade_drawdown_display'],  # Already formatted as percentage
                        trade['open_time'].strftime('%Y-%m-%d %H:%M:%S'),
                        trade['duration_display']
                    ])
            else:
                all_data.append(['No open positions'])
            
            all_data.append([''])
            
            # CLOSED TRADES GRAND TOTAL - MOVED TO BE BELOW OPEN TRADES
            all_data.append(['🎯 CLOSED TRADES GRAND TOTAL'])
            all_data.append(['Total Trades', 'Winning', 'Losing', 'Win Rate', 'Total PNL', 'Avg PNL'])
            all_data.append([
                total_closed_trades,
                winning_trades,
                losing_trades,
                f"{win_rate:.1f}%",  # Keep as percentage
                total_closed_profit, # Raw number
                avg_profit # Raw number
            ])
            
            all_data.append([''])
            
            # Closed Trades Section - GROUPED BY DATE
            all_data.append(['📋 CLOSED TRADES - GROUPED BY DATE'])
            
            if sorted_dates:
                for date_key in sorted_dates:
                    date_data = closed_trades_by_date[date_key]
                    
                    # Date Summary Header
                    daily_win_rate = (date_data['winning_trades'] / date_data['trade_count'] * 100) if date_data['trade_count'] > 0 else 0
                    daily_avg_profit = date_data['daily_total_profit'] / date_data['trade_count'] if date_data['trade_count'] > 0 else 0
                    
                    all_data.append([''])
                    all_data.append([f"📅 {date_data['date_display']} - SUMMARY"])
                    all_data.append(['Total Trades', 'Winning', 'Losing', 'Win Rate', 'Daily PNL', 'Avg PNL', 'Total Lots'])
                    all_data.append([
                        date_data['trade_count'],
                        date_data['winning_trades'],
                        date_data['losing_trades'],
                        f"{daily_win_rate:.1f}%",  # Keep as percentage
                        date_data['daily_total_profit'], # Raw number
                        daily_avg_profit, # Raw number
                        sum(trade['lots'] for trade in date_data['trades'])
                    ])
                    
                    # Individual trades for this date
                    all_data.append([''])
                    all_data.append(['Buy/Sell', 'Open Price', 'Close Price', 'Lots', 'PNL', 'Open Time', 'Close Time', 'Duration'])
                    
                    # Sort trades by time (newest first within the same date)
                    date_data['trades'].sort(key=lambda x: x['close_time'], reverse=True)
                    
                    for trade in date_data['trades']:
                        all_data.append([
                            trade['type'],
                            trade['open_price'],  # Raw number
                            trade['close_price'], # Raw number
                            trade['lots'],
                            trade['profit'],      # Raw number
                            trade['open_time_display'],
                            trade['close_time_display'],
                            self.format_duration(trade['duration'])
                        ])
                    
                    all_data.append([''])  # Empty row between dates
                
            else:
                all_data.append(['No closed trades'])
            
            return all_data
            
        except Exception as e:
            print(f"❌ Error getting instrument data for {instrument}: {e}")
            return []
        finally:
            mt5.shutdown()
    
    def process_account(self, terminal_name, path, spreadsheet, next_update_in=None):
        """Process a single MT5 account and update ALL sheets"""
        if not self.initialize_mt5(path, terminal_name):
            return False
        
        try:
            account = mt5.account_info()
            if not account:
                return False
            
            # Get all existing sheets for this terminal
            sheets = self.get_all_sheets(spreadsheet, terminal_name)
            
            # Get all open positions to detect instruments that need sheets
            positions = mt5.positions_get()
            if positions:
                for pos in positions:
                    instrument = pos.symbol
                    sheet_name = f"{terminal_name}_{instrument}"
                    
                    # Check if this instrument sheet exists
                    if instrument not in sheets:
                        print(f"   📝 Creating sheet for {instrument}...")
                        new_sheet = self.create_sheet(spreadsheet, sheet_name)
                        if new_sheet:
                            sheets[instrument] = new_sheet
            
            if not sheets:
                print(f"   📊 No sheets found for {terminal_name}")
                return True
            
            success_count = 0
            total_count = len(sheets)
            
            # Update summary sheet
            if sheets.get('summary'):
                if self.update_single_sheet(sheets['summary'], 'summary', terminal_name, next_update_in=next_update_in):
                    success_count += 1
                else:
                    print(f"   ❌ Failed to update summary sheet")
            
            # Update instrument sheets
            for instrument, worksheet in sheets.items():
                if instrument == 'summary' or not worksheet:
                    continue
                
                if self.update_single_sheet(worksheet, 'instrument', terminal_name, instrument, next_update_in):
                    success_count += 1
                else:
                    print(f"   ❌ Failed to update {instrument} sheet")
            
            # Console output
            print(f"   📊 Update summary: {success_count}/{total_count} sheets successful")
            print(f"   👤 Account: {account.login}")
            print(f"   💰 Balance: ${account.balance:.2f}, Equity: ${account.equity:.2f}")
            
            # Save persistent data
            self.save_persistent_data()
            
            return success_count > 0
            
        except Exception as e:
            print(f"❌ Error processing {terminal_name}: {e}")
            return False
        finally:
            mt5.shutdown()
    
    def auto_update_loop(self, interval=120):
        """Auto-update loop with comprehensive error handling"""
        print("🚀 MT5 Trading Export to Google Sheets - SIMPLIFIED")
        print("=" * 70)
        print(f"⏰ Update every {interval} seconds")
        print("📊 OPTIMIZATIONS:")
        print("   • ✅ NO BORDERS (faster updates)")
        print("   • ✅ RAW NUMBERS for PNL/Balances")
        print("   • ✅ PERCENTAGES for Win Rate & Drawdown")
        print("   • ✅ LIVE PNL in Account Summary")
        print("   • ✅ CLOSED TRADES GRAND TOTAL below Open Trades")
        print("   • ✅ 4 CLEAN TABLES with blank rows")
        print("   • ✅ Right alignment only")
        print("   • ✅ Reduced API calls")
        print("🕐 All times in IST")
        print("⏹️  Press Ctrl+C to stop")
        print("=" * 70)
        
        spreadsheet = self.setup_google_sheets()
        if not spreadsheet:
            return
        
        update_count = 0
        try:
            while self.is_running:
                update_count += 1
                current_ist = datetime.now(self.ist)
                self.next_update_time = current_ist + timedelta(seconds=interval)
                
                print(f"\n🔄 UPDATE #{update_count} - {current_ist.strftime('%Y-%m-%d %H:%M:%S %Z')} (IST)")
                print("-" * 50)
                
                # Calculate next update time for display
                next_update_in = f"{interval}s"
                
                success_count = 0
                for terminal_name, path in self.terminals.items():
                    print(f"\n🎯 Processing {terminal_name}...")
                    if self.process_account(terminal_name, path, spreadsheet, next_update_in):
                        success_count += 1
                    time.sleep(3)  # Small delay between accounts
                
                print(f"\n✅ Update #{update_count} completed at {datetime.now(self.ist).strftime('%H:%M:%S')}")
                print(f"📊 Results: {success_count}/{len(self.terminals)} accounts successful")
                
                if self.is_running:
                    # Wait synchronously for next update
                    wait_start = datetime.now(self.ist)
                    for i in range(interval, 0, -1):
                        if not self.is_running:
                            break
                        time_left = f"{i:2d}s"
                        current_time = datetime.now(self.ist)
                        elapsed = (current_time - wait_start).seconds
                        print(f"\r⏳ Next update in {time_left} (elapsed: {elapsed}s)", end="", flush=True)
                        time.sleep(1)
                    print("\r" + " " * 60, end="\r")
                
        except KeyboardInterrupt:
            print("\n\n🛑 Stopped by user")
            self.save_persistent_data()
        except Exception as e:
            print(f"\n\n❌ Error: {e}")
            self.save_persistent_data()
        finally:
            self.is_running = False
    
    def one_time_export(self):
        """One-time export"""
        print("📤 One-time MT5 Trading Export")
        spreadsheet = self.setup_google_sheets()
        if not spreadsheet:
            return
        
        for terminal_name, path in self.terminals.items():
            print(f"\n🎯 Processing {terminal_name}...")
            self.process_account(terminal_name, path, spreadsheet)
        
        self.save_persistent_data()
        print("✅ Export completed!")

def main():
    exporter = MT5SheetsExporter()
    
    if len(sys.argv) > 1:
        if sys.argv[1] == "once":
            exporter.one_time_export()
        elif sys.argv[1] == "interval":
            interval = int(sys.argv[2]) if len(sys.argv) > 2 else 120
            exporter.auto_update_loop(interval=interval)
        else:
            print("Usage:")
            print("  python mt5_sheets_exporter.py once      - One-time export")
            print("  python mt5_sheets_exporter.py           - Auto-update every 120s")
            print("  python mt5_sheets_exporter.py interval 30 - Auto-update every 30s")
    else:
        exporter.auto_update_loop(interval=120)

if __name__ == "__main__":
    main()