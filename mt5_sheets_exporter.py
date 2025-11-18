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
        self.fix_existing_data()  # Fix any existing data inconsistencies
    
    def datetime_to_string(self, dt):
        """Convert datetime to string for JSON serialization"""
        if dt is None:
            return None
        if isinstance(dt, datetime):
            return dt.isoformat()
        return dt
    
    def string_to_datetime(self, dt_str):
        """Convert string back to datetime"""
        if dt_str is None:
            return None
        if isinstance(dt_str, str):
            try:
                # Try parsing with timezone info
                return datetime.fromisoformat(dt_str)
            except ValueError:
                try:
                    # Try parsing without timezone info
                    return datetime.strptime(dt_str, '%Y-%m-%d %H:%M:%S')
                except ValueError:
                    return None
        return dt_str
    
    def load_persistent_data(self):
        """Load persistent data from file to maintain drawdown history with robust error handling"""
        try:
            if os.path.exists(self.data_file):
                with open(self.data_file, 'r') as f:
                    data = json.load(f)
                    self.initial_balance = data.get('initial_balance', {})
                    self.trade_history = data.get('trade_history', {})
                    self.instrument_history = data.get('instrument_history', {})
                    self.account_drawdown_history = data.get('account_drawdown_history', {})
                print("✅ Loaded persistent data")
                
                # Convert string dates back to datetime objects
                self.convert_dates_to_datetime()
                
                # Fix missing keys in existing data
                self.fix_missing_data_keys()
                
                # Migrate existing data to new BUY/SELL structure
                self.migrate_to_buy_sell_sessions()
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
    
    def migrate_to_buy_sell_sessions(self):
        """Migrate existing instrument data to new BUY/SELL session structure"""
        try:
            migrated_count = 0
            # Create a copy of keys to avoid modification during iteration
            existing_keys = list(self.instrument_history.keys())
            
            for old_key in existing_keys:
                # Skip keys that already have BUY/SELL suffix
                if old_key.endswith('_BUY') or old_key.endswith('_SELL'):
                    continue
                
                # This is an old-style key, migrate it to TOTAL
                old_data = self.instrument_history[old_key]
                
                # Create new key for TOTAL
                new_key = old_key + "_TOTAL"
                self.instrument_history[new_key] = old_data.copy()
                
                # Mark position_type for clarity
                self.instrument_history[new_key]['position_type'] = 'TOTAL'
                
                migrated_count += 1
                print(f"   🔄 Migrated {old_key} to {new_key}")
            
            if migrated_count > 0:
                print(f"✅ Migrated {migrated_count} instrument records to new session structure")
                self.save_persistent_data()
                
        except Exception as e:
            print(f"❌ Error migrating to BUY/SELL sessions: {e}")
    
    def convert_dates_to_datetime(self):
        """Convert string dates back to datetime objects after loading from JSON"""
        try:
            # Convert instrument history dates
            for instrument_key, history in self.instrument_history.items():
                if 'all_time_max_drawdown_date' in history and history['all_time_max_drawdown_date']:
                    history['all_time_max_drawdown_date'] = self.string_to_datetime(history['all_time_max_drawdown_date'])
                if 'session_reset_time' in history and history['session_reset_time']:
                    history['session_reset_time'] = self.string_to_datetime(history['session_reset_time'])
                if 'session_start_time' in history and history['session_start_time']:
                    history['session_start_time'] = self.string_to_datetime(history['session_start_time'])
            
            print("✅ Converted string dates to datetime objects")
        except Exception as e:
            print(f"❌ Error converting dates to datetime: {e}")
    
    def fix_missing_data_keys(self):
        """Fix missing keys in existing persistent data"""
        try:
            # Fix account drawdown history
            for terminal_name, history in self.account_drawdown_history.items():
                if 'max_account_drawdown' not in history:
                    history['max_account_drawdown'] = 0.0
                if 'current_account_drawdown' not in history:
                    history['current_account_drawdown'] = 0.0
                if 'lowest_equity' not in history:
                    history['lowest_equity'] = self.initial_balance.get(terminal_name, 0.0)
            
            # Fix instrument history
            for instrument_key, history in self.instrument_history.items():
                if 'max_instrument_drawdown' not in history:
                    history['max_instrument_drawdown'] = 0.0
                if 'current_instrument_drawdown' not in history:
                    history['current_instrument_drawdown'] = 0.0
                if 'all_time_max_drawdown' not in history:
                    history['all_time_max_drawdown'] = 0.0
                if 'all_time_max_drawdown_date' not in history:
                    history['all_time_max_drawdown_date'] = None
                # NEW: Add peak details tracking
                if 'all_time_max_drawdown_balance' not in history:
                    history['all_time_max_drawdown_balance'] = None
                if 'all_time_max_drawdown_lots' not in history:
                    history['all_time_max_drawdown_lots'] = None
                if 'all_time_max_drawdown_pnl' not in history:
                    history['all_time_max_drawdown_pnl'] = None
                # Add session reset tracking
                if 'session_reset_time' not in history:
                    history['session_reset_time'] = None
                if 'session_max_drawdown' not in history:
                    history['session_max_drawdown'] = 0.0
                # Add session duration tracking
                if 'session_start_time' not in history:
                    history['session_start_time'] = None
                # Add position type for BUY/SELL/TOTAL
                if 'position_type' not in history:
                    history['position_type'] = 'TOTAL'  # Default for existing data
            
            # Fix trade history
            for trade_key, history in self.trade_history.items():
                if 'max_trade_drawdown' not in history:
                    history['max_trade_drawdown'] = 0.0
                if 'current_trade_drawdown' not in history:
                    history['current_trade_drawdown'] = 0.0
            
            print("✅ Fixed missing data keys in persistent storage")
            
        except Exception as e:
            print(f"❌ Error fixing missing data keys: {e}")
    
    def fix_existing_data(self):
        """Fix existing data where session max > all-time max"""
        try:
            print("🔧 Checking for data inconsistencies...")
            fixes_applied = 0
            
            # Fix instrument history
            for instrument_key, history in self.instrument_history.items():
                if ('max_instrument_drawdown' in history and 
                    'all_time_max_drawdown' in history and
                    history['max_instrument_drawdown'] > history['all_time_max_drawdown']):
                    # Fix the data - all-time should be at least as high as session max
                    history['all_time_max_drawdown'] = history['max_instrument_drawdown']
                    # Update the date to current time since we're fixing it now
                    history['all_time_max_drawdown_date'] = datetime.now(self.ist)
                    fixes_applied += 1
                    print(f"   ✅ Fixed {instrument_key}: All-Time Max DD updated to {history['all_time_max_drawdown']:.2f}%")
            
            # Fix account drawdown history
            for terminal_name, history in self.account_drawdown_history.items():
                if ('max_account_drawdown' in history and 
                    'current_account_drawdown' in history and
                    history['max_account_drawdown'] < history['current_account_drawdown']):
                    # This shouldn't happen, but fix it if it does
                    history['max_account_drawdown'] = history['current_account_drawdown']
                    fixes_applied += 1
                    print(f"   ✅ Fixed {terminal_name} account drawdown")
            
            if fixes_applied > 0:
                print(f"✅ Applied {fixes_applied} data fixes")
                self.save_persistent_data()
            else:
                print("✅ No data inconsistencies found")
                
        except Exception as e:
            print(f"❌ Error fixing existing data: {e}")
    
    def save_persistent_data(self):
        """Save persistent data to file with proper datetime serialization"""
        try:
            # Create a copy of data with datetime objects converted to strings
            data_to_save = {
                'initial_balance': self.initial_balance,
                'trade_history': self.trade_history,
                'instrument_history': {},
                'account_drawdown_history': self.account_drawdown_history
            }
            
            # Convert instrument history dates to strings
            for instrument_key, history in self.instrument_history.items():
                history_copy = history.copy()
                if 'all_time_max_drawdown_date' in history_copy and history_copy['all_time_max_drawdown_date']:
                    history_copy['all_time_max_drawdown_date'] = self.datetime_to_string(history_copy['all_time_max_drawdown_date'])
                if 'session_reset_time' in history_copy and history_copy['session_reset_time']:
                    history_copy['session_reset_time'] = self.datetime_to_string(history_copy['session_reset_time'])
                if 'session_start_time' in history_copy and history_copy['session_start_time']:
                    history_copy['session_start_time'] = self.datetime_to_string(history_copy['session_start_time'])
                data_to_save['instrument_history'][instrument_key] = history_copy
            
            with open(self.data_file, 'w') as f:
                json.dump(data_to_save, f, indent=2, default=str)
            print("✅ Persistent data saved successfully")
        except Exception as e:
            print(f"❌ Error saving persistent data: {e}")
            import traceback
            traceback.print_exc()
    
    def convert_drawdown_to_balance_based(self, terminal_name, current_balance):
        """Convert existing drawdown data from initial-capital-based to balance-based"""
        print(f"🔄 Converting drawdown data for {terminal_name} to balance-based calculation...")
        
        if terminal_name not in self.initial_balance:
            print(f"   ⚠️ No initial balance found for {terminal_name}")
            return
        
        old_initial_balance = self.initial_balance[terminal_name]
        
        if old_initial_balance <= 0 or current_balance <= 0:
            print(f"   ⚠️ Invalid balances for conversion")
            return
        
        conversion_ratio = current_balance / old_initial_balance
        print(f"   📊 Conversion ratio: {conversion_ratio:.4f}")
        
        # Convert account drawdown history
        if terminal_name in self.account_drawdown_history:
            old_history = self.account_drawdown_history[terminal_name]
            
            # Convert percentages using the ratio
            if 'max_account_drawdown' in old_history:
                old_max_dd = old_history['max_account_drawdown']
                new_max_dd = old_max_dd * conversion_ratio
                old_history['max_account_drawdown'] = new_max_dd
                print(f"   ✅ Account Max DD: {old_max_dd:.2f}% → {new_max_dd:.2f}%")
            
            if 'current_account_drawdown' in old_history:
                old_current_dd = old_history['current_account_drawdown']
                new_current_dd = old_current_dd * conversion_ratio
                old_history['current_account_drawdown'] = new_current_dd
                print(f"   ✅ Account Current DD: {old_current_dd:.2f}% → {new_current_dd:.2f}%")
        
        # Convert instrument drawdown history
        converted_instruments = 0
        for instrument_key, history in self.instrument_history.items():
            if instrument_key.startswith(terminal_name + "_"):
                # Convert all drawdown values
                for key in ['max_instrument_drawdown', 'current_instrument_drawdown', 
                           'all_time_max_drawdown', 'session_max_drawdown']:
                    if key in history and history[key] > 0:
                        old_value = history[key]
                        new_value = old_value * conversion_ratio
                        history[key] = new_value
                        if key == 'all_time_max_drawdown':  # Only log all-time to avoid spam
                            print(f"   ✅ {instrument_key} {key}: {old_value:.2f}% → {new_value:.2f}%")
                
                converted_instruments += 1
        
        # Convert trade drawdown history  
        converted_trades = 0
        for trade_key, history in self.trade_history.items():
            if trade_key.startswith(terminal_name + "_"):
                for key in ['max_trade_drawdown', 'current_trade_drawdown']:
                    if key in history and history[key] > 0:
                        old_value = history[key]
                        new_value = old_value * conversion_ratio
                        history[key] = new_value
                converted_trades += 1
        
        # Update initial balance to current balance for future calculations
        self.initial_balance[terminal_name] = current_balance
        
        print(f"   📈 Conversion complete: {converted_instruments} instruments, {converted_trades} trades")
        self.save_persistent_data()
    
    def reset_drawdown_history(self):
        """Reset all drawdown history - USE WITH CAUTION"""
        print("🔄 Resetting ALL drawdown history...")
        
        confirm = input("❌ This will DELETE all historical drawdown data. Type 'YES' to confirm: ")
        if confirm != 'YES':
            print("✅ Reset cancelled.")
            return
        
        self.trade_history = {}
        self.instrument_history = {}
        self.account_drawdown_history = {}
        
        self.save_persistent_data()
        print("✅ All drawdown history reset successfully!")
    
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
        if seconds is None or seconds < 0:
            return "00:00:00"
        
        days = seconds // (24 * 3600)
        hours = (seconds % (24 * 3600)) // 3600
        minutes = (seconds % 3600) // 60
        seconds = seconds % 60
        
        if days > 0:
            return f"{int(days)}d {int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}"
        else:
            return f"{int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}"
    
    def format_avg_duration(self, seconds):
        """Format average duration in a shorter format"""
        if seconds <= 0:
            return "00:00"
        
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        
        if hours > 0:
            return f"{int(hours)}h {int(minutes):02d}m"
        else:
            return f"{int(minutes)}m"
    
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
    
    def get_all_sheets(self, spreadsheet, terminal_name):
        """Get all existing sheets for this terminal and create missing ones automatically"""
        sheets = {}
        
        try:
            # Get or create summary sheet
            summary_sheet_name = f"{terminal_name}_Summary"
            try:
                sheets['summary'] = spreadsheet.worksheet(summary_sheet_name)
                print(f"   ✅ Found summary sheet: {summary_sheet_name}")
            except gspread.WorksheetNotFound:
                print(f"   ⚠️ Summary sheet not found, creating: {summary_sheet_name}")
                sheets['summary'] = spreadsheet.add_worksheet(title=summary_sheet_name, rows=100, cols=20)
                print(f"   ✅ Created summary sheet: {summary_sheet_name}")
            
            # Get all worksheets and find instrument sheets for this terminal
            all_worksheets = spreadsheet.worksheets()
            terminal_prefix = f"{terminal_name}_"
            
            # First, get existing instrument sheets
            for worksheet in all_worksheets:
                sheet_title = worksheet.title
                if sheet_title.startswith(terminal_prefix) and sheet_title != summary_sheet_name:
                    # Extract instrument name (everything after terminal name and underscore)
                    instrument = sheet_title[len(terminal_prefix):]
                    if instrument:  # Only add if instrument name is not empty
                        sheets[instrument] = worksheet
                        print(f"   ✅ Found instrument sheet: {sheet_title}")
                    else:
                        print(f"   ⚠️ Skipping empty instrument name sheet: {sheet_title}")
            
            print(f"   📊 Total sheets found: {len(sheets)} (1 summary + {len(sheets)-1} instruments)")
            return sheets
            
        except Exception as e:
            print(f"❌ Error getting sheets for {terminal_name}: {e}")
            return {}
    
    def create_instrument_sheet_if_missing(self, spreadsheet, terminal_name, instrument):
        """Create an instrument sheet if it doesn't exist"""
        sheet_name = f"{terminal_name}_{instrument}"
        try:
            worksheet = spreadsheet.worksheet(sheet_name)
            print(f"   ✅ Instrument sheet already exists: {sheet_name}")
            return worksheet
        except gspread.WorksheetNotFound:
            try:
                print(f"   ⚠️ Instrument sheet not found, creating: {sheet_name}")
                worksheet = spreadsheet.add_worksheet(title=sheet_name, rows=100, cols=20)
                print(f"   ✅ Created instrument sheet: {sheet_name}")
                return worksheet
            except Exception as e:
                print(f"   ❌ Failed to create instrument sheet {sheet_name}: {e}")
                return None
    
    def get_current_instruments(self, terminal_name):
        """Get list of instruments that currently have open positions"""
        instruments = []
        if not self.initialize_mt5(self.terminals[terminal_name], terminal_name):
            return instruments
        
        try:
            positions = mt5.positions_get()
            if positions:
                for pos in positions:
                    if pos.symbol not in instruments:
                        instruments.append(pos.symbol)
            return instruments
        except Exception as e:
            print(f"❌ Error getting current instruments for {terminal_name}: {e}")
            return []
        finally:
            mt5.shutdown()
    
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
    
    def calculate_account_drawdown(self, terminal_name, current_equity, current_balance):
        """Calculate account drawdown based on CURRENT BALANCE - PERSISTENT"""
        if current_balance <= 0:
            return 0.0, 0.0, current_equity
        
        # Use CURRENT BALANCE instead of initial capital
        current_drawdown = ((current_balance - current_equity) / current_balance) * 100
        
        # Initialize if first time
        if terminal_name not in self.account_drawdown_history:
            self.account_drawdown_history[terminal_name] = {
                'max_account_drawdown': 0.0,
                'current_account_drawdown': 0.0,
                'lowest_equity': current_equity
            }
        
        history = self.account_drawdown_history[terminal_name]
        
        # Update lowest equity
        if current_equity < history['lowest_equity']:
            history['lowest_equity'] = current_equity
        
        # Update max drawdown if current is worse
        if current_drawdown > history['max_account_drawdown']:
            history['max_account_drawdown'] = current_drawdown
        
        history['current_account_drawdown'] = current_drawdown
        
        return current_drawdown, history['max_account_drawdown'], history['lowest_equity']
    
    def calculate_trade_drawdown(self, ticket, current_profit, terminal_name, current_balance):
        """Calculate individual trade drawdown based on CURRENT BALANCE"""
        trade_key = f"{terminal_name}_{ticket}"
        
        if trade_key not in self.trade_history:
            self.trade_history[trade_key] = {
                'max_trade_drawdown': 0.0,
                'current_trade_drawdown': 0.0
            }
        
        history = self.trade_history[trade_key]
        
        # Calculate trade drawdown as percentage of CURRENT BALANCE
        if current_balance > 0:
            if current_profit < 0:
                current_drawdown = (abs(current_profit) / current_balance) * 100
            else:
                current_drawdown = 0.0
        else:
            current_drawdown = 0.0
        
        # Update max drawdown
        if current_drawdown > history['max_trade_drawdown']:
            history['max_trade_drawdown'] = current_drawdown
        
        history['current_trade_drawdown'] = current_drawdown
        
        return current_drawdown, history['max_trade_drawdown']
    
    def calculate_instrument_drawdown(self, terminal_name, symbol, total_profit, current_balance, has_open_positions, total_lots=0, position_type="TOTAL"):
        """Calculate instrument drawdown with separate sessions for BUY, SELL, and TOTAL positions"""
        instrument_key = f"{terminal_name}_{symbol}_{position_type}"
        current_time = datetime.now(self.ist)
        
        if instrument_key not in self.instrument_history:
            self.instrument_history[instrument_key] = {
                'max_instrument_drawdown': 0.0,
                'current_instrument_drawdown': 0.0,
                'all_time_max_drawdown': 0.0,
                'all_time_max_drawdown_date': None,
                'all_time_max_drawdown_balance': None,
                'all_time_max_drawdown_lots': None,
                'all_time_max_drawdown_pnl': None,
                'session_max_drawdown': 0.0,
                'session_reset_time': None,
                'session_start_time': None,
                'position_type': position_type
            }
        
        history = self.instrument_history[instrument_key]
        
        # Calculate instrument drawdown as percentage of CURRENT BALANCE
        if current_balance > 0:
            if total_profit < 0:
                current_drawdown = (abs(total_profit) / current_balance) * 100
            else:
                current_drawdown = 0.0
        else:
            current_drawdown = 0.0
        
        # SEPARATE SESSION LOGIC FOR BUY/SELL/TOTAL
        if not has_open_positions:
            # Reset session if no positions of this type
            if history['session_reset_time'] is None or history['session_max_drawdown'] > 0:
                history['session_max_drawdown'] = 0.0
                history['session_reset_time'] = current_time
                history['session_start_time'] = None
                print(f"   🔄 {position_type} session reset for {symbol} (no {position_type} positions)")
        else:
            # Update session drawdown for this position type
            if current_drawdown > history['session_max_drawdown']:
                history['session_max_drawdown'] = current_drawdown
            
            # Set session start time if this is the beginning of a new session
            if history['session_start_time'] is None:
                history['session_start_time'] = current_time
                print(f"   🕒 {position_type} session started for {symbol} at {current_time.strftime('%H:%M:%S')}")
        
        # Calculate session duration
        session_duration = None
        if history['session_start_time'] is not None:
            session_duration = (current_time - history['session_start_time']).total_seconds()
        
        # Update current drawdown
        history['current_instrument_drawdown'] = current_drawdown
        
        # Update max instrument drawdown
        if current_drawdown > history['max_instrument_drawdown']:
            history['max_instrument_drawdown'] = current_drawdown
        
        # Update all-time max drawdown
        current_max = max(history['max_instrument_drawdown'], history['session_max_drawdown'])
        if current_max > history['all_time_max_drawdown']:
            history['all_time_max_drawdown'] = current_max
            history['all_time_max_drawdown_date'] = current_time
            history['all_time_max_drawdown_balance'] = current_balance
            history['all_time_max_drawdown_lots'] = total_lots
            history['all_time_max_drawdown_pnl'] = total_profit
            print(f"   📈 New all-time max drawdown for {symbol} {position_type}: {current_max:.2f}%")
        
        return (current_drawdown, 
                history['session_max_drawdown'],
                history['all_time_max_drawdown'],
                history['all_time_max_drawdown_date'],
                session_duration)
    
    def calculate_pnl_metrics(self, deals):
        """Calculate PNL metrics including Gross PNL, Commission, Swap, and Net PNL"""
        total_gross_pnl = 0.0
        total_commission = 0.0
        total_swap = 0.0
        
        if deals:
            for deal in deals:
                if deal.entry == 1:  # Closing deal
                    # Find opening deal to get opening commission
                    open_deal = None
                    for d in deals:
                        if d.position_id == deal.position_id and d.entry == 0 and d.symbol == deal.symbol:
                            open_deal = d
                            break
                    
                    # Calculate commission and swap
                    open_commission = open_deal.commission if open_deal else 0
                    close_commission = deal.commission
                    total_commission += open_commission + close_commission
                    total_swap += deal.swap
                    total_gross_pnl += deal.profit
        
        # Calculate net PNL
        total_net_pnl = total_gross_pnl + total_commission + total_swap
        
        return {
            'gross_pnl': total_gross_pnl,
            'commission': total_commission,
            'swap': total_swap,
            'net_pnl': total_net_pnl
        }
    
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
        """Apply only basic right alignment and text wrapping - NO BORDERS"""
        try:
            # Apply right alignment and text wrapping to all cells (single API call)
            worksheet.format("A:Z", {
                "horizontalAlignment": "RIGHT",
                "wrapStrategy": "WRAP"
            })
            print(f"   ✅ Simple formatting applied (right alignment + text wrapping)")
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
            
            # Apply simple formatting (right alignment + text wrapping, NO BORDERS)
            self.apply_simple_formatting(worksheet)
            
            print(f"   ✅ Successfully updated {sheet_name}")
            return True
            
        except Exception as e:
            print(f"   ❌ Failed to update {sheet_name}: {e}")
            return False
    
    def get_daily_pnl_summary(self, terminal_name):
        """Get daily PNL summary for Table 4 - WITH NET PROFIT"""
        if not self.initialize_mt5(self.terminals[terminal_name], terminal_name):
            return []
        
        try:
            # Get closed trades for all instruments
            from_time = datetime(2020, 1, 1).timestamp()
            deals = mt5.history_deals_get(from_time, datetime.now().timestamp())
            
            if not deals:
                return []
            
            # Group by date with net profit calculation
            daily_pnl = {}
            
            for deal in deals:
                if deal.entry == 1:  # Closing deal
                    # Convert to IST
                    close_time_ist = self.to_ist(deal.time)
                    date_key = close_time_ist.strftime('%Y-%m-%d')
                    date_display = close_time_ist.strftime('%d %b %Y')
                    
                    # Find opening deal to get opening commission
                    open_deal = None
                    for d in deals:
                        if d.position_id == deal.position_id and d.entry == 0 and d.symbol == deal.symbol:
                            open_deal = d
                            break
                    
                    # Calculate net profit (gross + commission + swap)
                    open_commission = open_deal.commission if open_deal else 0
                    close_commission = deal.commission
                    total_commission = open_commission + close_commission
                    swap = deal.swap
                    net_profit = deal.profit + total_commission + swap
                    
                    # Initialize date if not exists
                    if date_key not in daily_pnl:
                        daily_pnl[date_key] = {
                            'date_display': date_display,
                            'gross_pnl': 0,
                            'net_pnl': 0,
                            'total_commission': 0,
                            'total_swap': 0,
                            'trade_count': 0
                        }
                    
                    # Add to daily totals
                    daily_pnl[date_key]['gross_pnl'] += deal.profit
                    daily_pnl[date_key]['net_pnl'] += net_profit
                    daily_pnl[date_key]['total_commission'] += total_commission
                    daily_pnl[date_key]['total_swap'] += swap
                    daily_pnl[date_key]['trade_count'] += 1
            
            # Sort dates in descending order
            sorted_dates = sorted(daily_pnl.keys(), reverse=True)
            
            # Prepare data for display
            all_data = []
            
            if sorted_dates:
                all_data.append(['Date', 'Total Trades', 'Gross PNL', 'Commission', 'Swap', 'Net PNL'])
                
                for date_key in sorted_dates:
                    date_data = daily_pnl[date_key]
                    all_data.append([
                        date_data['date_display'],
                        date_data['trade_count'],
                        date_data['gross_pnl'],      # Raw number
                        date_data['total_commission'], # Raw number
                        date_data['total_swap'],     # Raw number
                        date_data['net_pnl']         # Raw number
                    ])
                
                # Grand total
                grand_total_gross = sum(date_data['gross_pnl'] for date_data in daily_pnl.values())
                grand_total_net = sum(date_data['net_pnl'] for date_data in daily_pnl.values())
                grand_total_commission = sum(date_data['total_commission'] for date_data in daily_pnl.values())
                grand_total_swap = sum(date_data['total_swap'] for date_data in daily_pnl.values())
                grand_total_trades = sum(date_data['trade_count'] for date_data in daily_pnl.values())
                
                all_data.append(['TOTAL', grand_total_trades, grand_total_gross, grand_total_commission, grand_total_swap, grand_total_net])
            
            return all_data
            
        except Exception as e:
            print(f"❌ Error getting daily PNL summary for {terminal_name}: {e}")
            return []
        finally:
            mt5.shutdown()

    def get_account_summary_data(self, terminal_name, next_update_in=None):
        """Get comprehensive account summary data with separate BUY/SELL session tracking"""
        if not self.initialize_mt5(self.terminals[terminal_name], terminal_name):
            return []
        
        try:
            account_info = mt5.account_info()
            positions = mt5.positions_get()
            current_ist = datetime.now(self.ist)
            
            if not account_info:
                print(f"❌ No account info for {terminal_name}")
                return []
            
            current_equity = account_info.equity
            current_balance = account_info.balance
            
            # Check if we need to convert from old initial-capital-based to new balance-based
            if terminal_name in self.initial_balance:
                old_initial = self.initial_balance[terminal_name]
                # If this is the first run with new system, convert existing data
                if old_initial != current_balance:
                    self.convert_drawdown_to_balance_based(terminal_name, current_balance)
            else:
                # First time seeing this account
                self.initialize_account_data(terminal_name, current_balance)
            
            # Now use the NEW calculation methods with current_balance
            current_account_drawdown, max_account_drawdown, lowest_equity = self.calculate_account_drawdown(
                terminal_name, current_equity, current_balance
            )
            
            # Get open trades data and calculate live PNL
            open_trades = []
            total_open_profit = 0
            total_open_trades = 0
            
            # Group open trades by instrument and type
            instrument_open_summary = {}
            
            if positions:
                for pos in positions:
                    # Get current price
                    tick = mt5.symbol_info_tick(pos.symbol)
                    current_price = tick.ask if pos.type == 0 else tick.bid if tick else pos.price_open
                    
                    # Convert to IST
                    open_time_ist = self.to_ist(pos.time)
                    duration_seconds = (current_ist - open_time_ist).total_seconds()
                    
                    # Calculate individual trade drawdown (but don't display it)
                    current_trade_drawdown, max_trade_drawdown = self.calculate_trade_drawdown(
                        pos.ticket, pos.profit, terminal_name, current_balance
                    )
                    
                    open_trades.append({
                        'symbol': pos.symbol,
                        'type': 'BUY' if pos.type == 0 else 'SELL',
                        'volume': pos.volume,
                        'open_price': pos.price_open,
                        'current_price': current_price,
                        'profit': pos.profit,  # Raw profit value
                        'open_time': open_time_ist,
                        'duration': duration_seconds
                    })
                    
                    # Group by instrument and type for summary
                    symbol = pos.symbol
                    trade_type = 'BUY' if pos.type == 0 else 'SELL'
                    
                    if symbol not in instrument_open_summary:
                        instrument_open_summary[symbol] = {
                            'BUY': {'volume': 0, 'profit': 0, 'trades': 0, 'has_positions': False},
                            'SELL': {'volume': 0, 'profit': 0, 'trades': 0, 'has_positions': False},
                            'total_profit': 0,
                            'total_volume': 0,
                            'total_trades': 0,
                            'has_open_positions': True
                        }
                    
                    instrument_open_summary[symbol][trade_type]['volume'] += pos.volume
                    instrument_open_summary[symbol][trade_type]['profit'] += pos.profit
                    instrument_open_summary[symbol][trade_type]['trades'] += 1
                    instrument_open_summary[symbol][trade_type]['has_positions'] = True
                    
                    instrument_open_summary[symbol]['total_profit'] += pos.profit
                    instrument_open_summary[symbol]['total_volume'] += pos.volume
                    instrument_open_summary[symbol]['total_trades'] += 1
                    
                    total_open_profit += pos.profit
                    total_open_trades += 1
            
            # Calculate live PNL (Equity - Balance)
            live_pnl = current_equity - current_balance
            
            # Get closed trades summary by instrument with NET PROFIT calculation
            from_time = datetime(2020, 1, 1).timestamp()
            deals = mt5.history_deals_get(from_time, datetime.now().timestamp())
            closed_trades_summary = {}
            total_closed_gross = 0
            total_closed_net = 0
            total_commission = 0
            total_swap = 0
            
            if deals:
                for deal in deals:
                    if deal.entry == 1:  # Closing deal
                        symbol = deal.symbol
                        
                        # Find opening deal to calculate duration and get opening commission
                        open_deal = None
                        for d in deals:
                            if d.position_id == deal.position_id and d.entry == 0 and d.symbol == symbol:
                                open_deal = d
                                break
                        
                        # Calculate duration
                        close_time_ist = self.to_ist(deal.time)
                        open_time_ist = self.to_ist(open_deal.time) if open_deal else close_time_ist
                        duration_seconds = (close_time_ist - open_time_ist).total_seconds()
                        
                        # Calculate net profit (gross + commission + swap)
                        open_commission = open_deal.commission if open_deal else 0
                        close_commission = deal.commission
                        total_trade_commission = open_commission + close_commission
                        swap = deal.swap
                        net_profit = deal.profit + total_trade_commission + swap
                        
                        if symbol not in closed_trades_summary:
                            closed_trades_summary[symbol] = {
                                'total_gross': 0,
                                'total_net': 0,
                                'total_commission': 0,
                                'total_swap': 0,
                                'trade_count': 0,
                                'winning_trades': 0,
                                'losing_trades': 0,
                                'total_duration': 0
                            }
                        
                        closed_trades_summary[symbol]['total_gross'] += deal.profit
                        closed_trades_summary[symbol]['total_net'] += net_profit
                        closed_trades_summary[symbol]['total_commission'] += total_trade_commission
                        closed_trades_summary[symbol]['total_swap'] += swap
                        closed_trades_summary[symbol]['trade_count'] += 1
                        closed_trades_summary[symbol]['total_duration'] += duration_seconds
                        
                        total_closed_gross += deal.profit
                        total_closed_net += net_profit
                        total_commission += total_trade_commission
                        total_swap += swap
                        
                        if net_profit > 0:
                            closed_trades_summary[symbol]['winning_trades'] += 1
                        else:
                            closed_trades_summary[symbol]['losing_trades'] += 1
            
            # Calculate PNL metrics (Gross PNL, Commission, Swap, Net PNL)
            pnl_metrics = self.calculate_pnl_metrics(deals)
            
            # Get daily PNL data for Table 4 (with net profit)
            daily_pnl_data = self.get_daily_pnl_summary(terminal_name)
            
            # Prepare summary data with 4 TABLES - SEPARATE BUY/SELL SESSIONS
            all_data = []
            
            # Header
            update_info = f"Last Updated: {current_ist.strftime('%Y-%m-%d %H:%M:%S %Z')} (IST)"
            if next_update_in is not None:
                update_info += f" | Next update in: {next_update_in}"
                
            all_data.append([f"ACCOUNT SUMMARY - {terminal_name}"])
            all_data.append([update_info])
            all_data.append([''])  # Blank row
            
            # TABLE 1: Account Summary - WITH LIVE PNL, GROSS PNL, COMMISSION, SWAP, NET PNL
            all_data.append(['💰 ACCOUNT SUMMARY'])
            all_data.append(['Balance', 'Equity', 'Initial Capital', 'Free Margin', 'Margin Used', 'Live PNL', 'Gross PNL', 'Commission', 'Swap', 'Net PNL', 'Current DD', 'Max DD'])
            all_data.append([
                current_balance,        # Raw number
                current_equity,         # Raw number
                self.initial_balance.get(terminal_name, current_balance),  # Raw number
                account_info.margin_free, # Raw number
                account_info.margin,    # Raw number
                live_pnl,               # Live PNL (raw number)
                pnl_metrics['gross_pnl'],  # Gross PNL
                pnl_metrics['commission'], # Commission
                pnl_metrics['swap'],      # Swap
                pnl_metrics['net_pnl'],   # Net PNL
                f"{current_account_drawdown:.2f}%",  # Keep as percentage
                f"{max_account_drawdown:.2f}%"       # Keep as percentage
            ])
            
            all_data.append([''])  # Blank row between tables
            all_data.append([''])  # Extra blank row
            
            # TABLE 2: Instrument-wise Open Trades Summary - SEPARATE BUY/SELL SESSIONS
            all_data.append(['📈 INSTRUMENT-WISE OPEN TRADES SUMMARY'])
            all_data.append(['Instrument', 'Type', 'Lots', 'PNL', 'Trades', 'Current DD', 'Session Max DD', 'Session Duration', 'All-Time Max DD', 'Peak Date', 'Peak Balance', 'Peak Lots', 'Peak PNL'])
            
            for symbol in sorted(instrument_open_summary.keys()):
                summary = instrument_open_summary[symbol]
                
                # Process BUY positions with separate session
                if summary['BUY']['trades'] > 0:
                    has_buy_positions = summary['BUY']['has_positions']
                    current_buy_dd, session_buy_max_dd, all_time_buy_max_dd, all_time_buy_date, buy_session_duration = self.calculate_instrument_drawdown(
                        terminal_name, symbol, summary['BUY']['profit'], current_balance, has_buy_positions, summary['BUY']['volume'], 'BUY'
                    )
                    
                    # Get BUY peak details
                    buy_key = f"{terminal_name}_{symbol}_BUY"
                    buy_history = self.instrument_history.get(buy_key, {})
                    buy_peak_balance = buy_history.get('all_time_max_drawdown_balance')
                    buy_peak_lots = buy_history.get('all_time_max_drawdown_lots')
                    buy_peak_pnl = buy_history.get('all_time_max_drawdown_pnl')
                    
                    buy_peak_date_display = all_time_buy_date.strftime('%d-%b %H:%M') if all_time_buy_date else 'Never'
                    buy_session_duration_display = self.format_duration(buy_session_duration) if buy_session_duration is not None else "00:00:00"
                    
                    all_data.append([
                        symbol,
                        'BUY',
                        summary['BUY']['volume'],
                        summary['BUY']['profit'],
                        summary['BUY']['trades'],
                        f"{current_buy_dd:.2f}%",
                        f"{session_buy_max_dd:.2f}%",
                        buy_session_duration_display,
                        f"{all_time_buy_max_dd:.2f}%",
                        buy_peak_date_display,
                        f"{buy_peak_balance:.2f}" if buy_peak_balance is not None else 'N/A',
                        f"{buy_peak_lots:.2f}" if buy_peak_lots is not None else 'N/A',
                        f"{buy_peak_pnl:.2f}" if buy_peak_pnl is not None else 'N/A'
                    ])
                
                # Process SELL positions with separate session
                if summary['SELL']['trades'] > 0:
                    has_sell_positions = summary['SELL']['has_positions']
                    current_sell_dd, session_sell_max_dd, all_time_sell_max_dd, all_time_sell_date, sell_session_duration = self.calculate_instrument_drawdown(
                        terminal_name, symbol, summary['SELL']['profit'], current_balance, has_sell_positions, summary['SELL']['volume'], 'SELL'
                    )
                    
                    # Get SELL peak details
                    sell_key = f"{terminal_name}_{symbol}_SELL"
                    sell_history = self.instrument_history.get(sell_key, {})
                    sell_peak_balance = sell_history.get('all_time_max_drawdown_balance')
                    sell_peak_lots = sell_history.get('all_time_max_drawdown_lots')
                    sell_peak_pnl = sell_history.get('all_time_max_drawdown_pnl')
                    
                    sell_peak_date_display = all_time_sell_date.strftime('%d-%b %H:%M') if all_time_sell_date else 'Never'
                    sell_session_duration_display = self.format_duration(sell_session_duration) if sell_session_duration is not None else "00:00:00"
                    
                    all_data.append([
                        symbol,
                        'SELL',
                        summary['SELL']['volume'],
                        summary['SELL']['profit'],
                        summary['SELL']['trades'],
                        f"{current_sell_dd:.2f}%",
                        f"{session_sell_max_dd:.2f}%",
                        sell_session_duration_display,
                        f"{all_time_sell_max_dd:.2f}%",
                        sell_peak_date_display,
                        f"{sell_peak_balance:.2f}" if sell_peak_balance is not None else 'N/A',
                        f"{sell_peak_lots:.2f}" if sell_peak_lots is not None else 'N/A',
                        f"{sell_peak_pnl:.2f}" if sell_peak_pnl is not None else 'N/A'
                    ])
                
                # Show total for instrument (combined session)
                has_any_positions = summary['total_trades'] > 0
                current_total_dd, session_total_max_dd, all_time_total_max_dd, all_time_total_date, total_session_duration = self.calculate_instrument_drawdown(
                    terminal_name, symbol, summary['total_profit'], current_balance, has_any_positions, summary['total_volume'], 'TOTAL'
                )
                
                total_key = f"{terminal_name}_{symbol}_TOTAL"
                total_history = self.instrument_history.get(total_key, {})
                total_peak_balance = total_history.get('all_time_max_drawdown_balance')
                total_peak_lots = total_history.get('all_time_max_drawdown_lots')
                total_peak_pnl = total_history.get('all_time_max_drawdown_pnl')
                
                total_peak_date_display = all_time_total_date.strftime('%d-%b %H:%M') if all_time_total_date else 'Never'
                total_session_duration_display = self.format_duration(total_session_duration) if total_session_duration is not None else "00:00:00"
                
                all_data.append([
                    f"{symbol} TOTAL",
                    'ALL',
                    summary['total_volume'],
                    summary['total_profit'],
                    summary['total_trades'],
                    f"{current_total_dd:.2f}%",
                    f"{session_total_max_dd:.2f}%",
                    total_session_duration_display,
                    f"{all_time_total_max_dd:.2f}%",
                    total_peak_date_display,
                    f"{total_peak_balance:.2f}" if total_peak_balance is not None else 'N/A',
                    f"{total_peak_lots:.2f}" if total_peak_lots is not None else 'N/A',
                    f"{total_peak_pnl:.2f}" if total_peak_pnl is not None else 'N/A'
                ])
                all_data.append([''])  # Blank row between instruments
            
            if not instrument_open_summary:
                all_data.append(['No open positions', '', '', '', '', '', '', '', '', '', '', '', ''])
            
            all_data.append([''])  # Blank row between tables
            all_data.append([''])  # Extra blank row
            
            # TABLE 3: Instrument-wise Closed Trades Summary WITH NET PROFIT
            all_data.append(['📋 INSTRUMENT-WISE CLOSED TRADES SUMMARY'])
            all_data.append(['Instrument', 'Total Trades', 'Winning', 'Losing', 'Win Rate', 'Gross PNL', 'Commission', 'Swap', 'Net PNL', 'Avg Duration'])
            
            for symbol in sorted(closed_trades_summary.keys()):
                summary = closed_trades_summary[symbol]
                win_rate = (summary['winning_trades'] / summary['trade_count'] * 100) if summary['trade_count'] > 0 else 0
                avg_gross = summary['total_gross'] / summary['trade_count'] if summary['trade_count'] > 0 else 0
                avg_net = summary['total_net'] / summary['trade_count'] if summary['trade_count'] > 0 else 0
                avg_duration = summary['total_duration'] / summary['trade_count'] if summary['trade_count'] > 0 else 0
                
                all_data.append([
                    symbol,
                    summary['trade_count'],
                    summary['winning_trades'],
                    summary['losing_trades'],
                    f"{win_rate:.1f}%",  # Keep as percentage
                    summary['total_gross'], # Raw number
                    summary['total_commission'], # Raw number
                    summary['total_swap'], # Raw number
                    summary['total_net'],  # Raw number
                    self.format_avg_duration(avg_duration)  # Average duration
                ])
            
            if not closed_trades_summary:
                all_data.append(['No closed trades', '', '', '', '', '', '', '', ''])
            
            all_data.append([''])  # Blank row between tables
            all_data.append([''])  # Extra blank row
            
            # TABLE 4: Date-wise PNL Summary (with net profit)
            all_data.append(['📅 DATE-WISE PNL SUMMARY'])
            
            if daily_pnl_data:
                for row in daily_pnl_data:
                    all_data.append(row)
            else:
                all_data.append(['No daily PNL data available'])
            
            return all_data
            
        except Exception as e:
            print(f"❌ Error getting account summary for {terminal_name}: {e}")
            import traceback
            traceback.print_exc()
            return []
        finally:
            mt5.shutdown()

    def get_instrument_data(self, terminal_name, instrument, next_update_in=None):
        """Get detailed data for individual instrument sheet - DATE-WISE CLOSED TRADES - SEPARATE BUY/SELL SESSIONS"""
        if not self.initialize_mt5(self.terminals[terminal_name], terminal_name):
            return []
        
        try:
            account_info = mt5.account_info()
            current_ist = datetime.now(self.ist)
            
            if not account_info:
                return []
            
            current_equity = account_info.equity
            current_balance = account_info.balance
            
            # Get open trades for this instrument
            positions = mt5.positions_get(symbol=instrument)
            open_trades = []
            total_open_profit = 0
            total_open_lots = 0
            
            # Group open trades by type for this instrument
            instrument_open_summary = {
                'BUY': {'volume': 0, 'profit': 0, 'trades': 0, 'has_positions': False},
                'SELL': {'volume': 0, 'profit': 0, 'trades': 0, 'has_positions': False},
                'total_profit': 0,
                'total_volume': 0,
                'total_trades': 0
            }
            
            if positions:
                for pos in positions:
                    if pos.symbol == instrument:
                        # Get current price
                        tick = mt5.symbol_info_tick(pos.symbol)
                        current_price = tick.ask if pos.type == 0 else tick.bid if tick else pos.price_open
                        
                        # Convert to IST
                        open_time_ist = self.to_ist(pos.time)
                        duration_seconds = (current_ist - open_time_ist).total_seconds()
                        
                        # Calculate individual trade drawdown (but don't display it)
                        current_trade_drawdown, max_trade_drawdown = self.calculate_trade_drawdown(
                            pos.ticket, pos.profit, terminal_name, current_balance
                        )
                        
                        trade_type = 'BUY' if pos.type == 0 else 'SELL'
                        
                        open_trades.append({
                            'ticket': pos.ticket,
                            'type': trade_type,
                            'volume': pos.volume,
                            'open_price': pos.price_open,
                            'current_price': current_price,
                            'profit': pos.profit,
                            'open_time': open_time_ist,
                            'duration': duration_seconds
                        })
                        
                        # Update instrument summary
                        instrument_open_summary[trade_type]['volume'] += pos.volume
                        instrument_open_summary[trade_type]['profit'] += pos.profit
                        instrument_open_summary[trade_type]['trades'] += 1
                        instrument_open_summary[trade_type]['has_positions'] = True
                        
                        instrument_open_summary['total_profit'] += pos.profit
                        instrument_open_summary['total_volume'] += pos.volume
                        instrument_open_summary['total_trades'] += 1
                        
                        total_open_profit += pos.profit
                        total_open_lots += pos.volume
            
            # Get closed trades for this instrument with NET PROFIT calculation - GROUP BY DATE
            from_time = datetime(2020, 1, 1).timestamp()
            deals = mt5.history_deals_get(from_time, datetime.now().timestamp())
            closed_trades_by_date = {}
            closed_trades_summary = {
                'total_gross': 0,
                'total_net': 0,
                'total_commission': 0,
                'total_swap': 0,
                'trade_count': 0,
                'winning_trades': 0,
                'losing_trades': 0,
                'total_duration': 0
            }
            
            if deals:
                for deal in deals:
                    if deal.entry == 1 and deal.symbol == instrument:  # Closing deal for this instrument
                        # Find opening deal to calculate duration and get opening commission
                        open_deal = None
                        for d in deals:
                            if d.position_id == deal.position_id and d.entry == 0 and d.symbol == instrument:
                                open_deal = d
                                break
                        
                        # Calculate duration
                        close_time_ist = self.to_ist(deal.time)
                        date_key = close_time_ist.strftime('%Y-%m-%d')
                        date_display = close_time_ist.strftime('%d %b %Y')
                        
                        open_time_ist = self.to_ist(open_deal.time) if open_deal else close_time_ist
                        duration_seconds = (close_time_ist - open_time_ist).total_seconds()
                        
                        # Calculate net profit (gross + commission + swap)
                        open_commission = open_deal.commission if open_deal else 0
                        close_commission = deal.commission
                        total_trade_commission = open_commission + close_commission
                        swap = deal.swap
                        net_profit = deal.profit + total_trade_commission + swap
                        
                        # Group by date
                        if date_key not in closed_trades_by_date:
                            closed_trades_by_date[date_key] = {
                                'date_display': date_display,
                                'trades': [],
                                'total_gross': 0,
                                'total_net': 0,
                                'total_commission': 0,
                                'total_swap': 0,
                                'trade_count': 0
                            }
                        
                        trade_data = {
                            'ticket': deal.ticket,
                            'type': 'BUY' if deal.type == 0 else 'SELL',
                            'volume': deal.volume,
                            'open_price': open_deal.price if open_deal else 0,
                            'close_price': deal.price,
                            'gross_profit': deal.profit,
                            'commission': total_trade_commission,
                            'swap': swap,
                            'net_profit': net_profit,
                            'open_time': open_time_ist,
                            'close_time': close_time_ist,
                            'duration': duration_seconds
                        }
                        
                        closed_trades_by_date[date_key]['trades'].append(trade_data)
                        closed_trades_by_date[date_key]['total_gross'] += deal.profit
                        closed_trades_by_date[date_key]['total_net'] += net_profit
                        closed_trades_by_date[date_key]['total_commission'] += total_trade_commission
                        closed_trades_by_date[date_key]['total_swap'] += swap
                        closed_trades_by_date[date_key]['trade_count'] += 1
                        
                        # Update overall summary
                        closed_trades_summary['total_gross'] += deal.profit
                        closed_trades_summary['total_net'] += net_profit
                        closed_trades_summary['total_commission'] += total_trade_commission
                        closed_trades_summary['total_swap'] += swap
                        closed_trades_summary['trade_count'] += 1
                        closed_trades_summary['total_duration'] += duration_seconds
                        
                        if net_profit > 0:
                            closed_trades_summary['winning_trades'] += 1
                        else:
                            closed_trades_summary['losing_trades'] += 1
            
            # Calculate instrument drawdown with separate BUY/SELL/TOTAL sessions
            has_buy_positions = instrument_open_summary['BUY']['has_positions']
            has_sell_positions = instrument_open_summary['SELL']['has_positions']
            has_any_positions = len(open_trades) > 0
            
            # BUY session
            current_buy_dd, session_buy_max_dd, all_time_buy_max_dd, all_time_buy_date, buy_session_duration = self.calculate_instrument_drawdown(
                terminal_name, instrument, instrument_open_summary['BUY']['profit'], current_balance, has_buy_positions, instrument_open_summary['BUY']['volume'], 'BUY'
            )
            
            # SELL session
            current_sell_dd, session_sell_max_dd, all_time_sell_max_dd, all_time_sell_date, sell_session_duration = self.calculate_instrument_drawdown(
                terminal_name, instrument, instrument_open_summary['SELL']['profit'], current_balance, has_sell_positions, instrument_open_summary['SELL']['volume'], 'SELL'
            )
            
            # TOTAL session
            current_total_dd, session_total_max_dd, all_time_total_max_dd, all_time_total_date, total_session_duration = self.calculate_instrument_drawdown(
                terminal_name, instrument, total_open_profit, current_balance, has_any_positions, total_open_lots, 'TOTAL'
            )
            
            # Get additional peak details for TOTAL
            total_key = f"{terminal_name}_{instrument}_TOTAL"
            total_history = self.instrument_history.get(total_key, {})
            total_peak_balance = total_history.get('all_time_max_drawdown_balance')
            total_peak_lots = total_history.get('all_time_max_drawdown_lots')
            total_peak_pnl = total_history.get('all_time_max_drawdown_pnl')
            
            # Format dates for display
            total_peak_date_display = all_time_total_date.strftime('%d-%b %H:%M') if all_time_total_date else 'Never'
            
            # Format session durations
            buy_session_duration_display = self.format_duration(buy_session_duration) if buy_session_duration is not None else "00:00:00"
            sell_session_duration_display = self.format_duration(sell_session_duration) if sell_session_duration is not None else "00:00:00"
            total_session_duration_display = self.format_duration(total_session_duration) if total_session_duration is not None else "00:00:00"
            
            # Prepare instrument data - DATE-WISE CLOSED TRADES - SEPARATE BUY/SELL SESSIONS
            all_data = []
            
            # Header
            update_info = f"Last Updated: {current_ist.strftime('%Y-%m-%d %H:%M:%S %Z')} (IST)"
            if next_update_in is not None:
                update_info += f" | Next update in: {next_update_in}"
                
            all_data.append([f"INSTRUMENT DETAILS - {terminal_name} - {instrument}"])
            all_data.append([update_info])
            all_data.append([''])  # Blank row
            
            # TABLE 1: Instrument Performance Summary - SEPARATE BUY/SELL SESSIONS
            all_data.append(['📊 INSTRUMENT PERFORMANCE SUMMARY'])
            all_data.append(['Session Type', 'Current DD', 'Session Max DD', 'Session Duration', 'All-Time Max DD', 'Peak Date', 'Peak Balance', 'Peak Lots', 'Peak PNL', 'Open PNL', 'Total Lots'])
            
            # BUY session row
            all_data.append([
                'BUY',
                f"{current_buy_dd:.2f}%",
                f"{session_buy_max_dd:.2f}%",
                buy_session_duration_display,
                f"{all_time_buy_max_dd:.2f}%",
                all_time_buy_date.strftime('%d-%b %H:%M') if all_time_buy_date else 'Never',
                'N/A',  # BUY-specific peak balance not tracked separately
                'N/A',  # BUY-specific peak lots not tracked separately
                'N/A',  # BUY-specific peak PNL not tracked separately
                instrument_open_summary['BUY']['profit'],
                instrument_open_summary['BUY']['volume']
            ])
            
            # SELL session row
            all_data.append([
                'SELL',
                f"{current_sell_dd:.2f}%",
                f"{session_sell_max_dd:.2f}%",
                sell_session_duration_display,
                f"{all_time_sell_max_dd:.2f}%",
                all_time_sell_date.strftime('%d-%b %H:%M') if all_time_sell_date else 'Never',
                'N/A',  # SELL-specific peak balance not tracked separately
                'N/A',  # SELL-specific peak lots not tracked separately
                'N/A',  # SELL-specific peak PNL not tracked separately
                instrument_open_summary['SELL']['profit'],
                instrument_open_summary['SELL']['volume']
            ])
            
            # TOTAL session row
            all_data.append([
                'TOTAL',
                f"{current_total_dd:.2f}%",
                f"{session_total_max_dd:.2f}%",
                total_session_duration_display,
                f"{all_time_total_max_dd:.2f}%",
                total_peak_date_display,
                f"{total_peak_balance:.2f}" if total_peak_balance is not None else 'N/A',
                f"{total_peak_lots:.2f}" if total_peak_lots is not None else 'N/A',
                f"{total_peak_pnl:.2f}" if total_peak_pnl is not None else 'N/A',
                total_open_profit,
                total_open_lots
            ])
            
            all_data.append([''])  # Blank row
            all_data.append([''])  # Extra blank row
            
            # TABLE 2: Open Trades Summary by Type
            all_data.append(['📈 OPEN TRADES SUMMARY'])
            all_data.append(['Type', 'Lots', 'PNL', 'Trades'])
            
            for trade_type in ['BUY', 'SELL']:
                if instrument_open_summary[trade_type]['trades'] > 0:
                    all_data.append([
                        trade_type,
                        instrument_open_summary[trade_type]['volume'],
                        instrument_open_summary[trade_type]['profit'],
                        instrument_open_summary[trade_type]['trades']
                    ])
            
            # Add total row
            if instrument_open_summary['total_trades'] > 0:
                all_data.append([
                    'TOTAL',
                    instrument_open_summary['total_volume'],
                    instrument_open_summary['total_profit'],
                    instrument_open_summary['total_trades']
                ])
            else:
                all_data.append(['No open positions', '', '', ''])
            
            all_data.append([''])  # Blank row
            all_data.append([''])  # Extra blank row
            
            # TABLE 3: Open Trades Detailed View - SEPARATED INTO BUY AND SELL TABLES
            all_data.append(['🎯 OPEN TRADES DETAILED VIEW - BUY TRADES'])
            all_data.append(['Type', 'Lots', 'Open Price', 'Current Price', 'PNL', 'Open Time', 'Duration'])
            
            # Separate BUY and SELL trades
            buy_trades = [trade for trade in open_trades if trade['type'] == 'BUY']
            sell_trades = [trade for trade in open_trades if trade['type'] == 'SELL']
            
            # Sort by open time (recent first)
            buy_trades_sorted = sorted(buy_trades, key=lambda x: x['open_time'], reverse=True)
            sell_trades_sorted = sorted(sell_trades, key=lambda x: x['open_time'], reverse=True)
            
            # Display BUY trades
            for trade in buy_trades_sorted:
                all_data.append([
                    trade['type'],
                    trade['volume'],
                    trade['open_price'],
                    trade['current_price'],
                    trade['profit'],
                    trade['open_time'].strftime('%Y-%m-%d %H:%M:%S'),
                    self.format_duration(trade['duration'])
                ])
            
            # Add BUY summary row
            if buy_trades:
                buy_total_volume = sum(trade['volume'] for trade in buy_trades)
                buy_total_profit = sum(trade['profit'] for trade in buy_trades)
                
                all_data.append([
                    'BUY TOTAL',
                    buy_total_volume,
                    '',  # No open price for summary
                    '',  # No current price for summary
                    buy_total_profit,
                    '',  # No open time for summary
                    ''   # No duration for summary
                ])
            
            all_data.append([''])  # Blank row between BUY and SELL tables
            
            # SELL TRADES TABLE
            all_data.append(['🎯 OPEN TRADES DETAILED VIEW - SELL TRADES'])
            all_data.append(['Type', 'Lots', 'Open Price', 'Current Price', 'PNL', 'Open Time', 'Duration'])
            
            # Display SELL trades
            for trade in sell_trades_sorted:
                all_data.append([
                    trade['type'],
                    trade['volume'],
                    trade['open_price'],
                    trade['current_price'],
                    trade['profit'],
                    trade['open_time'].strftime('%Y-%m-%d %H:%M:%S'),
                    self.format_duration(trade['duration'])
                ])
            
            # Add SELL summary row
            if sell_trades:
                sell_total_volume = sum(trade['volume'] for trade in sell_trades)
                sell_total_profit = sum(trade['profit'] for trade in sell_trades)
                
                all_data.append([
                    'SELL TOTAL',
                    sell_total_volume,
                    '',  # No open price for summary
                    '',  # No current price for summary
                    sell_total_profit,
                    '',  # No open time for summary
                    ''   # No duration for summary
                ])
            
            if not open_trades:
                all_data.append(['No open positions', '', '', '', '', '', ''])
            
            all_data.append([''])  # Blank row
            all_data.append([''])  # Extra blank row
            
            # TABLE 4: Closed Trades Summary
            all_data.append(['📋 CLOSED TRADES SUMMARY'])
            all_data.append(['Total Trades', 'Winning', 'Losing', 'Win Rate', 'Gross PNL', 'Commission', 'Swap', 'Net PNL', 'Avg Duration'])
            
            if closed_trades_summary['trade_count'] > 0:
                win_rate = (closed_trades_summary['winning_trades'] / closed_trades_summary['trade_count'] * 100)
                avg_duration = closed_trades_summary['total_duration'] / closed_trades_summary['trade_count']
                
                all_data.append([
                    closed_trades_summary['trade_count'],
                    closed_trades_summary['winning_trades'],
                    closed_trades_summary['losing_trades'],
                    f"{win_rate:.1f}%",
                    closed_trades_summary['total_gross'],
                    closed_trades_summary['total_commission'],
                    closed_trades_summary['total_swap'],
                    closed_trades_summary['total_net'],
                    self.format_avg_duration(avg_duration)
                ])
            else:
                all_data.append(['No closed trades', '', '', '', '', '', '', '', ''])
            
            all_data.append([''])  # Blank row
            all_data.append([''])  # Extra blank row
            
            # TABLE 5: Closed Trades Detailed View - DATE-WISE (RECENT FIRST)
            all_data.append(['📝 CLOSED TRADES DETAILED VIEW - DATE WISE'])
            all_data.append(['Date', 'Type', 'Lots', 'Open Price', 'Close Price', 'Gross PNL', 'Commission', 'Swap', 'Net PNL', 'Open Time', 'Close Time', 'Duration'])
            
            # Sort dates in descending order (recent first)
            sorted_dates = sorted(closed_trades_by_date.keys(), reverse=True)
            
            for date_key in sorted_dates:
                date_data = closed_trades_by_date[date_key]
                
                # Add date header
                all_data.append([f"=== {date_data['date_display']} ===", '', '', '', '', '', '', '', '', '', '', ''])
                
                # Sort trades within this date by close time (recent first)
                date_trades_sorted = sorted(date_data['trades'], key=lambda x: x['close_time'], reverse=True)
                
                # Display all trades for this date
                for trade in date_trades_sorted:
                    all_data.append([
                        '',  # Empty date cell for subsequent rows
                        trade['type'],
                        trade['volume'],
                        trade['open_price'],
                        trade['close_price'],
                        trade['gross_profit'],
                        trade['commission'],
                        trade['swap'],
                        trade['net_profit'],
                        trade['open_time'].strftime('%Y-%m-%d %H:%M:%S'),
                        trade['close_time'].strftime('%Y-%m-%d %H:%M:%S'),
                        self.format_duration(trade['duration'])
                    ])
                
                # Add date summary row
                all_data.append([
                    f"{date_data['date_display']} TOTAL",
                    'ALL',
                    sum(trade['volume'] for trade in date_trades_sorted),
                    '',  # No open price for summary
                    '',  # No close price for summary
                    date_data['total_gross'],
                    date_data['total_commission'],
                    date_data['total_swap'],
                    date_data['total_net'],
                    '',  # No open time for summary
                    '',  # No close time for summary
                    ''   # No duration for summary
                ])
                
                all_data.append([''])  # Blank row between dates
            
            if not closed_trades_by_date:
                all_data.append(['No closed trades', '', '', '', '', '', '', '', '', '', '', ''])
            
            return all_data
            
        except Exception as e:
            print(f"❌ Error getting instrument data for {terminal_name} - {instrument}: {e}")
            import traceback
            traceback.print_exc()
            return []
        finally:
            mt5.shutdown()

    def update_all_sheets(self, spreadsheet):
        """Update all sheets for all terminals with auto sheet creation"""
        print(f"\n🔄 Starting update cycle at {datetime.now(self.ist).strftime('%Y-%m-%d %H:%M:%S %Z')}")
        
        success_count = 0
        total_count = 0
        
        for terminal_name, terminal_path in self.terminals.items():
            print(f"\n📊 Processing {terminal_name}...")
            
            # Get all sheets for this terminal (with auto-creation for summary)
            sheets = self.get_all_sheets(spreadsheet, terminal_name)
            
            if not sheets:
                print(f"   ⚠️ No sheets found for {terminal_name}")
                continue
            
            # Calculate next update time
            current_time = datetime.now(self.ist)
            next_update = current_time + timedelta(minutes=1)
            next_update_in = self.format_duration(int((next_update - current_time).total_seconds()))
            
            # Get current instruments with open positions to create sheets dynamically
            current_instruments = self.get_current_instruments(terminal_name)
            
            # Create sheets for instruments with open positions
            for instrument in current_instruments:
                if instrument not in sheets:
                    worksheet = self.create_instrument_sheet_if_missing(spreadsheet, terminal_name, instrument)
                    if worksheet:
                        sheets[instrument] = worksheet
            
            # Update summary sheet
            if sheets.get('summary'):
                total_count += 1
                if self.update_single_sheet(sheets['summary'], 'summary', terminal_name, next_update_in=next_update_in):
                    success_count += 1
            
            # Update instrument sheets
            for instrument, worksheet in sheets.items():
                if instrument != 'summary':
                    total_count += 1
                    if self.update_single_sheet(worksheet, 'instrument', terminal_name, instrument, next_update_in):
                        success_count += 1
        
        # Save persistent data after update
        self.save_persistent_data()
        
        print(f"\n📈 Update completed: {success_count}/{total_count} sheets updated successfully")
        return success_count, total_count

    def run_continuous_updates(self):
        """Run continuous updates every minute"""
        print("🚀 Starting MT5 to Google Sheets Exporter")
        print("⏰ Updates will run every minute")
        print("⏸️  Press Ctrl+C to stop\n")
        
        spreadsheet = self.setup_google_sheets()
        if not spreadsheet:
            print("❌ Failed to connect to Google Sheets. Exiting.")
            return
        
        while self.is_running:
            try:
                success_count, total_count = self.update_all_sheets(spreadsheet)
                
                # Calculate next update time
                current_time = datetime.now(self.ist)
                next_update = current_time + timedelta(minutes=1)
                self.next_update_time = next_update
                
                # Wait for next update
                wait_seconds = (next_update - datetime.now(self.ist)).total_seconds()
                if wait_seconds > 0:
                    print(f"⏳ Next update at {next_update.strftime('%H:%M:%S')} (in {int(wait_seconds)} seconds)")
                    
                    # Wait in chunks to allow for keyboard interrupt
                    chunk_size = 5  # seconds
                    while wait_seconds > 0 and self.is_running:
                        time.sleep(min(chunk_size, wait_seconds))
                        wait_seconds -= chunk_size
                
            except KeyboardInterrupt:
                print("\n\n⏹️  Stopping MT5 to Google Sheets Exporter...")
                self.is_running = False
                break
            except Exception as e:
                print(f"❌ Unexpected error in main loop: {e}")
                print("🔄 Restarting in 30 seconds...")
                time.sleep(30)
        
        print("✅ MT5 to Google Sheets Exporter stopped successfully")

def main():
    """Main function"""
    exporter = MT5SheetsExporter()
    
    # Uncomment the next line to reset all historical drawdown data (USE WITH CAUTION)
    # exporter.reset_drawdown_history()
    
    exporter.run_continuous_updates()

if __name__ == "__main__":
    main()