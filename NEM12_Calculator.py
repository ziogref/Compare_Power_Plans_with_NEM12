import tkinter as tk
from tkinter import ttk, filedialog
import csv
from datetime import datetime

class NEM12Comparator(tk.Tk):
    def __init__(self):
        super().__init__()
        
        self.title("NEM12 Power Price Comparator")
        self.geometry("1100x800")
        self.minsize(900, 600)
        
        # Apply a cleaner theme if available
        style = ttk.Style(self)
        if 'clam' in style.theme_names():
            style.theme_use('clam')
            
        # Configure fonts and basic styling
        style.configure("TLabel", font=("Segoe UI", 10))
        style.configure("TButton", font=("Segoe UI", 10, "bold"))
        style.configure("Header.TLabel", font=("Segoe UI", 11, "bold"), padding=5)
        style.configure("Total.TLabel", font=("Segoe UI", 11, "bold"), foreground="#2e7d32")
        style.configure("Card.TFrame", background="#f5f5f5")
        
        # Application State
        self.usage_data = {}        # Format: {'E1': 450.5, 'B1': 120.2}
        self.aggregated_tou = {}    # Format: {'E1': {0: {0: 1.5, 30: 2.1...}, 1: {...}}} mapped by weekday, minute
        self.total_days = 0
        self.companies = []
        
        self.setup_ui()

    def setup_ui(self):
        # 1. Top Header Frame (File Loading and Info)
        header_frame = ttk.Frame(self, padding=(15, 15))
        header_frame.pack(fill=tk.X)
        
        self.load_btn = ttk.Button(header_frame, text="Load NEM12 File", command=self.load_file)
        self.load_btn.pack(side=tk.LEFT, padx=(0, 15))
        
        self.info_label = ttk.Label(header_frame, text="No data loaded. Please select an NEM12 CSV file.", style="Header.TLabel")
        self.info_label.pack(side=tk.LEFT)
        
        # 2. Scrollable Middle Frame (For Multiple Power Companies)
        self.canvas = tk.Canvas(self, highlightthickness=0, bg="#e0e0e0")
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        
        self.scrollable_frame = ttk.Frame(self.canvas)
        self.scrollable_frame.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        
        self.canvas_window = self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
        self.canvas.bind("<Configure>", self.on_canvas_configure)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        
        self.canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=15, pady=5)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y, before=self.canvas)
        
        # 3. Bottom Footer Frame (Global Controls and Status)
        footer_frame = ttk.Frame(self, padding=(15, 10))
        footer_frame.pack(fill=tk.X, side=tk.BOTTOM)
        
        self.add_company_btn = ttk.Button(footer_frame, text="+ Add Power Company", command=self.add_company, state=tk.DISABLED)
        self.add_company_btn.pack(side=tk.LEFT)
        
        self.status_var = tk.StringVar(value="Ready.")
        status_label = ttk.Label(footer_frame, textvariable=self.status_var, foreground="#555")
        status_label.pack(side=tk.RIGHT)

    def on_canvas_configure(self, event):
        self.canvas.itemconfig(self.canvas_window, width=event.width)

    def get_tariff_name(self, code):
        mapping = {
            'E1': 'General Power (E1)',
            'E2': 'Controlled Load. Eg Heating/Hotwater (E2)',
            'B1': 'Solar Export (B1)'
        }
        return mapping.get(code, f"Tariff {code}")

    def parse_time(self, hhmm, ampm, is_end=False):
        """Converts HH:MM AM/PM into minutes from midnight (0 to 1440)"""
        try:
            parts = hhmm.split(':')
            if len(parts) != 2: return None
            h, m = int(parts[0]), int(parts[1])
            
            if h < 0 or h > 12 or m < 0 or m > 59: return None
            if h == 12: h = 0 # 12 AM/PM base correction
            if ampm == 'PM': h += 12
                
            mins = h * 60 + m
            if is_end and mins == 0:
                mins = 1440 # Midnight at the end of the day wraps to 1440
            return mins
        except ValueError:
            return None

    def format_time(self, mins):
        h = mins // 60
        m = mins % 60
        ampm = "AM"
        if h >= 12:
            ampm = "PM"
            if h > 12: h -= 12
        if h == 0: h = 12
        return f"{h:02d}:{m:02d} {ampm}"

    def load_file(self):
        filepath = filedialog.askopenfilename(
            title="Select NEM12 File",
            filetypes=[("CSV/NEM12 Files", "*.csv"), ("All Files", "*.*")]
        )
        if not filepath:
            return
            
        self.status_var.set(f"Parsing {filepath}...")
        self.update_idletasks()
        
        usage, tou, days = self.parse_nem12(filepath)
        
        if not usage:
            self.status_var.set("Error: No valid interval usage data found in the file.")
            return
            
        self.usage_data = usage
        self.aggregated_tou = tou
        self.total_days = days
        
        usage_str = " | ".join([f"{t}: {v:.2f} kWh" for t, v in usage.items()])
        self.info_label.config(text=f"Analyzed {days} days of data -> {usage_str}")
        self.status_var.set("File loaded successfully.")
        
        for widget in self.scrollable_frame.winfo_children():
            widget.destroy()
        self.companies.clear()
        
        self.add_company_btn.config(state=tk.NORMAL)
        self.add_company()

    def parse_nem12(self, filepath):
        """Parses the NEM12 CSV file for both Flat Rate and Time of Use (TOU) allocations."""
        usage = {}
        aggregated_tou = {}
        unique_days = set()
        current_tariff = None
        interval_length = 30
        
        try:
            with open(filepath, 'r', newline='') as f:
                reader = csv.reader(f)
                for row in reader:
                    if not row: continue
                    record_indicator = row[0].strip()
                    
                    if record_indicator == '200' and len(row) > 8:
                        current_tariff = row[4].strip()
                        try:
                            interval_length = int(row[8].strip())
                        except ValueError:
                            interval_length = 30
                            
                        if current_tariff and current_tariff not in usage:
                            usage[current_tariff] = 0.0
                            aggregated_tou[current_tariff] = {d: {} for d in range(7)}
                            
                    elif record_indicator == '300':
                        if not current_tariff: continue
                        
                        weekday = 0
                        if len(row) > 1:
                            date_str = row[1].strip()
                            unique_days.add(date_str)
                            try:
                                dt = datetime.strptime(date_str, "%Y%m%d")
                                weekday = dt.weekday()
                            except ValueError:
                                continue
                                
                        num_intervals = int(1440 / interval_length)
                        max_idx = min(len(row), 2 + num_intervals)
                        
                        for i in range(2, max_idx):
                            try:
                                val = float(row[i].strip())
                                usage[current_tariff] += val
                                
                                start_min = (i - 2) * interval_length
                                if start_min not in aggregated_tou[current_tariff][weekday]:
                                    aggregated_tou[current_tariff][weekday][start_min] = 0.0
                                aggregated_tou[current_tariff][weekday][start_min] += val
                            except ValueError:
                                pass
        except Exception as e:
            self.status_var.set(f"File Parse Error: {e}")
            return {}, {}, 0
            
        return usage, aggregated_tou, len(unique_days)

    def add_company(self):
        template = self.companies[-1] if self.companies else None
        comp_idx = len(self.companies) + 1
        
        card_frame = ttk.LabelFrame(self.scrollable_frame, text=f"Power Company {comp_idx}", padding=15)
        card_frame.pack(fill=tk.X, padx=10, pady=10)
        
        comp_name = tk.StringVar(value=f"{template['name'].get()} Copy" if template else f"Company {comp_idx}")
        daily_fee = tk.StringVar(value=template['daily_fee'].get() if template else "0.0")
        import_discount = tk.StringVar(value=template['import_discount'].get() if template else "0.0")
        
        # --- Top Section: Details ---
        top_inner = ttk.Frame(card_frame)
        top_inner.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Label(top_inner, text="Provider Name:").pack(side=tk.LEFT, padx=(0, 5))
        ttk.Entry(top_inner, textvariable=comp_name, width=25).pack(side=tk.LEFT, padx=(0, 20))
        
        ttk.Label(top_inner, text="Daily Connection Fee ($/day):").pack(side=tk.LEFT, padx=(0, 5))
        ttk.Entry(top_inner, textvariable=daily_fee, width=8).pack(side=tk.LEFT)
        
        ttk.Label(top_inner, text="Import Discount (%):").pack(side=tk.LEFT, padx=(15, 5))
        ttk.Entry(top_inner, textvariable=import_discount, width=8).pack(side=tk.LEFT)
        
        # --- Middle Section: Tariffs ---
        tariffs_frame = ttk.Frame(card_frame)
        tariffs_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(tariffs_frame, text="Enter Rate for each Tariff (in cents/kWh) - Solar Feed-in is automatically subtracted:", foreground="#666").grid(row=0, column=0, columnspan=10, sticky=tk.W, pady=(0, 5))
        
        tariff_inputs = {}
        col = 0
        row_idx = 1
        
        for tariff in self.usage_data.keys():
            lbl_text = f"{self.get_tariff_name(tariff)} Rate:"
            ttk.Label(tariffs_frame, text=lbl_text).grid(row=row_idx, column=col, padx=(0, 5), pady=5, sticky=tk.W)
            
            t_var = tk.StringVar(value=template['tariffs'][tariff]['var'].get() if template else "0.0")
            entry_widget = ttk.Entry(tariffs_frame, textvariable=t_var, width=10)
            entry_widget.grid(row=row_idx, column=col+1, padx=(0, 20), pady=5)
            
            tariff_inputs[tariff] = {'var': t_var, 'entry': entry_widget}
            
            col += 2
            if col >= 4: # Narrow wrap to accommodate long names
                col = 0
                row_idx += 1

        # --- Tariff 93 (Time of Use) Toggle ---
        tou_var = tk.BooleanVar(value=template['tou_enabled'].get() if template else False)
        ttk.Checkbutton(card_frame, text="Enable Tariff 93 (Time of Use for General Power)", variable=tou_var, command=lambda: self.toggle_tou(company_data)).pack(fill=tk.X, pady=(10, 5), anchor=tk.W)
        
        tou_frame = ttk.LabelFrame(card_frame, text="Tariff 93 - Time Slots", padding=10)
        tou_error_var = tk.StringVar(value="")
        ttk.Label(tou_frame, textvariable=tou_error_var, foreground="red", font=("Segoe UI", 9, "bold")).pack(anchor=tk.W)
        
        slots_container = ttk.Frame(tou_frame)
        slots_container.pack(fill=tk.X, pady=5)
        
        ttk.Button(tou_frame, text="+ Add Time Slot", command=lambda: self.add_tou_slot(company_data, slots_container)).pack(anchor=tk.W)
        
        ttk.Separator(card_frame, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=10)
        
        # --- Bottom Section: Results ---
        results_frame = ttk.Frame(card_frame)
        results_frame.pack(fill=tk.X)
        
        res_labels = {}
        ttk.Label(results_frame, text="Calculated Costs:", style="Header.TLabel").grid(row=0, column=0, padx=(0, 15), pady=5, sticky=tk.W)
        
        l_daily = ttk.Label(results_frame, text="Total Daily Fee: $0.00")
        l_daily.grid(row=0, column=1, padx=10, sticky=tk.W)
        res_labels['daily'] = l_daily
        
        res_row = 1
        for tariff in self.usage_data.keys():
            l_t = ttk.Label(results_frame, text=f"{self.get_tariff_name(tariff)}: $0.00")
            l_t.grid(row=res_row, column=1, padx=10, pady=2, sticky=tk.W)
            res_labels[tariff] = l_t
            res_row += 1
            
        l_discount = ttk.Label(results_frame, text="Import Discount: -$0.00", foreground="#d32f2f")
        l_discount.grid(row=res_row, column=1, padx=10, pady=2, sticky=tk.W)
        res_labels['discount'] = l_discount
        res_row += 1
            
        l_total = ttk.Label(results_frame, text="Overall Total: $0.00", style="Total.TLabel")
        l_total.grid(row=res_row, column=1, padx=10, pady=10, sticky=tk.W)
        res_labels['total'] = l_total
        
        company_data = {
            'name': comp_name,
            'daily_fee': daily_fee,
            'import_discount': import_discount,
            'tariffs': tariff_inputs,
            'labels': res_labels,
            'tou_enabled': tou_var,
            'tou_frame': tou_frame,
            'slots_container': slots_container,
            'slots': [],
            'tou_error_var': tou_error_var,
            'results_frame': results_frame
        }
        self.companies.append(company_data)
        
        if tou_var.get():
            self.toggle_tou(company_data, from_clone=True)
            if template:
                for t_slot in template['slots']:
                    self.add_tou_slot(company_data, slots_container, template_slot=t_slot)
        
        # Bind traces
        daily_fee.trace_add('write', lambda *args: self.calculate_totals())
        import_discount.trace_add('write', lambda *args: self.calculate_totals())
        for t_data in tariff_inputs.values():
            t_data['var'].trace_add('write', lambda *args: self.calculate_totals())
            
        self.calculate_totals()

    def toggle_tou(self, comp, from_clone=False):
        if comp['tou_enabled'].get():
            comp['tou_frame'].pack(fill=tk.X, pady=5, before=comp['results_frame'])
            if 'E1' in comp['tariffs']:
                comp['tariffs']['E1']['entry'].config(state='disabled')
            
            if not from_clone and not comp['slots']:
                self.add_tou_slot(comp, comp['slots_container'], default_name="Peak")
                self.add_tou_slot(comp, comp['slots_container'], default_name="Off-Peak")
        else:
            comp['tou_frame'].pack_forget()
            if 'E1' in comp['tariffs']:
                comp['tariffs']['E1']['entry'].config(state='normal')
        self.calculate_totals()

    def add_tou_slot(self, comp, container, default_name=None, template_slot=None):
        slot = {}
        slot_idx = len(comp['slots']) + 1
        
        if template_slot:
            name_val = template_slot['name'].get()
        else:
            name_val = default_name if default_name else f"Slot {slot_idx}"
        
        frame = ttk.Frame(container, borderwidth=1, relief="solid")
        frame.pack(fill=tk.X, pady=3, padx=2)
        
        # Row 0
        ttk.Label(frame, text="Name:").grid(row=0, column=0, padx=2, pady=2, sticky=tk.W)
        slot['name'] = tk.StringVar(value=name_val)
        ttk.Entry(frame, textvariable=slot['name'], width=12).grid(row=0, column=1, padx=2, pady=2, sticky=tk.W)
        
        ttk.Label(frame, text="Rate(c/kWh):").grid(row=0, column=2, padx=2, pady=2, sticky=tk.W)
        slot['rate'] = tk.StringVar(value=template_slot['rate'].get() if template_slot else "0.0")
        ttk.Entry(frame, textvariable=slot['rate'], width=8).grid(row=0, column=3, padx=2, pady=2, sticky=tk.W)
        
        ttk.Button(frame, text="X", width=2, command=lambda: self.remove_tou_slot(comp, slot, frame)).grid(row=0, column=6, padx=5, sticky=tk.E)
        
        # Row 1 (Start / End times)
        ttk.Label(frame, text="Start:").grid(row=1, column=0, padx=2, pady=2, sticky=tk.W)
        f_start = ttk.Frame(frame)
        f_start.grid(row=1, column=1, columnspan=2, sticky=tk.W)
        slot['start_hhmm'] = tk.StringVar(value=template_slot['start_hhmm'].get() if template_slot else "12:00")
        ttk.Entry(f_start, textvariable=slot['start_hhmm'], width=6).pack(side=tk.LEFT)
        slot['start_ampm'] = tk.StringVar(value=template_slot['start_ampm'].get() if template_slot else "AM")
        ttk.Radiobutton(f_start, text="AM", variable=slot['start_ampm'], value="AM").pack(side=tk.LEFT)
        ttk.Radiobutton(f_start, text="PM", variable=slot['start_ampm'], value="PM").pack(side=tk.LEFT)
        
        ttk.Label(frame, text="End:").grid(row=1, column=3, padx=2, pady=2, sticky=tk.W)
        f_end = ttk.Frame(frame)
        f_end.grid(row=1, column=4, columnspan=2, sticky=tk.W)
        slot['end_hhmm'] = tk.StringVar(value=template_slot['end_hhmm'].get() if template_slot else "12:00")
        ttk.Entry(f_end, textvariable=slot['end_hhmm'], width=6).pack(side=tk.LEFT)
        slot['end_ampm'] = tk.StringVar(value=template_slot['end_ampm'].get() if template_slot else "PM")
        ttk.Radiobutton(f_end, text="AM", variable=slot['end_ampm'], value="AM").pack(side=tk.LEFT)
        ttk.Radiobutton(f_end, text="PM", variable=slot['end_ampm'], value="PM").pack(side=tk.LEFT)
        
        # Row 2 (Days)
        f_days = ttk.Frame(frame)
        f_days.grid(row=2, column=0, columnspan=6, sticky=tk.W, pady=2)
        ttk.Label(f_days, text="Days:").pack(side=tk.LEFT, padx=(2, 5))
        
        slot['days'] = []
        day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        for i, d in enumerate(day_names):
            init_val = template_slot['days'][i].get() if template_slot else True
            var = tk.BooleanVar(value=init_val)
            ttk.Checkbutton(f_days, text=d, variable=var).pack(side=tk.LEFT, padx=2)
            slot['days'].append(var)

        # Bind all variables to live calculation update
        vars_to_bind = [slot['rate'], slot['start_hhmm'], slot['start_ampm'], slot['end_hhmm'], slot['end_ampm']] + slot['days']
        for v in vars_to_bind:
            v.trace_add('write', lambda *args: self.calculate_totals())
            
        comp['slots'].append(slot)
        self.calculate_totals()

    def remove_tou_slot(self, comp, slot, frame):
        frame.destroy()
        comp['slots'].remove(slot)
        self.calculate_totals()

    def validate_and_map_tou(self, slots):
        """Analyzes all time slots to ensure full weekly coverage without gaps/overlaps."""
        coverage = {d: [False]*1440 for d in range(7)}
        rates_map = {d: [0.0]*1440 for d in range(7)}
        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        
        if not slots:
            return None, "Error: No time slots defined."
            
        for slot in slots:
            try:
                rate = float(slot['rate'].get() or 0.0)
            except ValueError:
                return None, f"Invalid rate in slot '{slot['name'].get()}'"
                
            start_m = self.parse_time(slot['start_hhmm'].get(), slot['start_ampm'].get(), False)
            end_m = self.parse_time(slot['end_hhmm'].get(), slot['end_ampm'].get(), True)
            
            if start_m is None or end_m is None:
                return None, f"Invalid time format (HH:MM) in slot '{slot['name'].get()}'"
                
            if start_m >= end_m:
                return None, f"Start time must be before End time in slot '{slot['name'].get()}' (For overnight, split into two parts crossing midnight: eg to 00:00 AM)"
                
            active_days = [var.get() for var in slot['days']]
            
            for d in range(7):
                if active_days[d]:
                    for m in range(start_m, end_m):
                        if coverage[d][m]:
                            return None, f"Time overlap detected on {day_names[d]} at {self.format_time(m)}"
                        coverage[d][m] = True
                        rates_map[d][m] = rate
                        
        # Gaps Detection
        for d in range(7):
            missing_start = None
            for m in range(1440):
                if not coverage[d][m]:
                    if missing_start is None: missing_start = m
                else:
                    if missing_start is not None:
                        return None, f"Missing time frame on {day_names[d]} from {self.format_time(missing_start)} to {self.format_time(m)}"
            
            if missing_start is not None:
                return None, f"Missing time frame on {day_names[d]} from {self.format_time(missing_start)} to 12:00 AM"
                
        return rates_map, ""

    def calculate_totals(self):
        """Processes flat rate logic vs advanced Time of Use interval matching simultaneously"""
        for comp in self.companies:
            # 1. Daily Connection Fee
            try:
                daily_fee_dollars = float(comp['daily_fee'].get() or 0.0)
            except ValueError:
                daily_fee_dollars = 0.0
                
            total_daily_fee_dollars = daily_fee_dollars * self.total_days
            comp['labels']['daily'].config(text=f"Total Daily Fee: ${total_daily_fee_dollars:.2f} ({self.total_days} days)")
            
            import_subtotal_dollars = 0.0
            solar_export_dollars = 0.0
            
            # 2. Tariff 93 Validation
            tou_rates_map = None
            if comp['tou_enabled'].get():
                tou_rates_map, error_msg = self.validate_and_map_tou(comp['slots'])
                comp['tou_error_var'].set(error_msg)
            
            # 3. Assess Tariffs
            for tariff, input_data in comp['tariffs'].items():
                usage_kwh = self.usage_data.get(tariff, 0.0)
                tariff_total_dollars = 0.0
                has_error = False
                
                # Check for Solar Export specifically
                if tariff == 'B1':
                    try:
                        rate_cents = float(input_data['var'].get() or 0.0)
                        rate_cents = abs(rate_cents) # Force positive for math subtraction
                    except ValueError:
                        rate_cents = 0.0
                    
                    tariff_total_dollars = (rate_cents * usage_kwh) / 100.0
                    solar_export_dollars += tariff_total_dollars
                    comp['labels'][tariff].config(text=f"{self.get_tariff_name(tariff)}: -${tariff_total_dollars:.2f}")
                    continue
                
                # Apply TOU logic strictly to E1 if enabled
                if tariff == 'E1' and comp['tou_enabled'].get():
                    if tou_rates_map is None:
                        has_error = True
                    elif 'E1' in self.aggregated_tou:
                        # Iterate through every minute of the mapped history 
                        for d in range(7):
                            for start_min, kwh in self.aggregated_tou['E1'][d].items():
                                rate = tou_rates_map[d][start_min]
                                tariff_total_dollars += (rate * kwh) / 100.0
                else:
                    # Flat Rate
                    try:
                        rate_cents = float(input_data['var'].get() or 0.0)
                    except ValueError:
                        rate_cents = 0.0
                    tariff_total_dollars = (rate_cents * usage_kwh) / 100.0
                
                # Update UI Output Label
                if has_error:
                    comp['labels'][tariff].config(text=f"{self.get_tariff_name(tariff)}: ERROR (Check Time Slots)")
                else:
                    if tariff == 'E1' and comp['tou_enabled'].get():
                        comp['labels'][tariff].config(text=f"{self.get_tariff_name(tariff)} (Time of Use): ${tariff_total_dollars:.2f}")
                    else:
                        comp['labels'][tariff].config(text=f"{self.get_tariff_name(tariff)}: ${tariff_total_dollars:.2f}")
                        
                    import_subtotal_dollars += tariff_total_dollars

            # 4. Import Discount
            try:
                discount_pct = float(comp['import_discount'].get() or 0.0)
            except ValueError:
                discount_pct = 0.0
                
            discount_dollars = import_subtotal_dollars * (discount_pct / 100.0)
            comp['labels']['discount'].config(text=f"Import Discount ({discount_pct}%): -${discount_dollars:.2f}")

            # 5. Overall Total
            overall_total_dollars = total_daily_fee_dollars + import_subtotal_dollars - discount_dollars - solar_export_dollars
                
            prefix = "-$" if overall_total_dollars < 0 else "$"
            abs_overall = abs(overall_total_dollars)
            comp['labels']['total'].config(text=f"Overall Total: {prefix}{abs_overall:.2f}")

if __name__ == "__main__":
    app = NEM12Comparator()
    app.mainloop()