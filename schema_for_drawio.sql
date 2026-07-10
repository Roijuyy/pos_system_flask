CREATE TABLE audit_logs (
	log_id INTEGER NOT NULL AUTO_INCREMENT, 
	table_name VARCHAR(50) NOT NULL, 
	record_id INTEGER NOT NULL, 
	action VARCHAR(10) CONSTRAINT chk_audit_action CHECK (action IN ('INSERT','UPDATE','DELETE')), 
	changed_by INTEGER, 
	changed_at DATETIME, 
	old_values TEXT, 
	new_values TEXT, 
	PRIMARY KEY (log_id)
);

CREATE TABLE branches (
	branch_id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	location VARCHAR(255), 
	phone VARCHAR(20), 
	is_active SMALLINT CONSTRAINT chk_branch_is_active CHECK (is_active IN (0,1)), 
	created_at DATETIME, 
	PRIMARY KEY (branch_id)
);

CREATE TABLE categories (
	category_id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	display_order INTEGER, 
	is_active SMALLINT, 
	image_path VARCHAR(255), 
	discount INTEGER DEFAULT '0', 
	PRIMARY KEY (category_id)
);

CREATE TABLE customers (
	customer_id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	phone VARCHAR(20), 
	email VARCHAR(255), 
	points_balance INTEGER, 
	total_spent_cents INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (customer_id), 
	UNIQUE (phone)
);

CREATE TABLE email_templates (
	template_id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	trigger_event VARCHAR(50) CONSTRAINT chk_emailtpl_trigger CHECK (trigger_event IN ('order_paid','low_stock','shift_report','reservation_confirm','order_cancelled','promotion','password_reset')), 
	subject VARCHAR(255) NOT NULL, 
	body_html TEXT NOT NULL, 
	is_active SMALLINT, 
	PRIMARY KEY (template_id)
);

CREATE TABLE permissions (
	permission_id INTEGER NOT NULL AUTO_INCREMENT, 
	permission_key VARCHAR(100) NOT NULL, 
	module VARCHAR(50) NOT NULL, 
	action VARCHAR(20) NOT NULL, 
	PRIMARY KEY (permission_id), 
	UNIQUE (permission_key)
);

CREATE TABLE roles (
	role_id INTEGER NOT NULL AUTO_INCREMENT, 
	role_name VARCHAR(50) NOT NULL, 
	role_slug VARCHAR(50), 
	description VARCHAR(255), 
	is_system_role SMALLINT, 
	created_at DATETIME, 
	PRIMARY KEY (role_id), 
	UNIQUE (role_name), 
	UNIQUE (role_slug)
);

CREATE TABLE suppliers (
	supplier_id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	contact_name VARCHAR(100), 
	phone VARCHAR(30), 
	email VARCHAR(100), 
	address VARCHAR(255), 
	image_path VARCHAR(255), 
	notes TEXT, 
	is_preferred SMALLINT NOT NULL, 
	is_active SMALLINT NOT NULL, 
	lead_time_days INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (supplier_id)
);

CREATE TABLE email_logs (
	email_log_id INTEGER NOT NULL AUTO_INCREMENT, 
	template_id INTEGER, 
	recipient_email VARCHAR(255) NOT NULL, 
	subject VARCHAR(255) NOT NULL, 
	reference_type VARCHAR(30), 
	reference_id INTEGER, 
	status VARCHAR(15) CONSTRAINT chk_emaillog_status CHECK (status IN ('pending','sent','failed','bounced','opened')), 
	retry_count INTEGER, 
	sent_at DATETIME, 
	error_message VARCHAR(500), 
	created_at DATETIME, 
	PRIMARY KEY (email_log_id), 
	CONSTRAINT fk_emaillog_template FOREIGN KEY(template_id) REFERENCES email_templates (template_id)
);

CREATE TABLE email_recipients (
	recipient_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	recipient_type VARCHAR(20) CONSTRAINT chk_emailrec_type CHECK (recipient_type IN ('customer','manager','supplier','staff')), 
	full_name VARCHAR(100) NOT NULL, 
	email VARCHAR(255) NOT NULL, 
	is_subscribed SMALLINT, 
	created_at DATETIME, 
	PRIMARY KEY (recipient_id), 
	CONSTRAINT fk_emailrec_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	UNIQUE (email)
);

CREATE TABLE employees (
	employee_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	role_id INTEGER, 
	full_name VARCHAR(100) NOT NULL, 
	email VARCHAR(255), 
	email_verified SMALLINT CONSTRAINT chk_emp_email_verified CHECK (email_verified IN (0,1)), 
	password_hash VARCHAR(255), 
	failed_login_count INTEGER, 
	locked_until DATETIME, 
	last_login_at DATETIME, 
	token_version INTEGER, 
	is_active SMALLINT CONSTRAINT chk_emp_is_active CHECK (is_active IN (0,1)), 
	hired_at DATETIME, 
	PRIMARY KEY (employee_id), 
	CONSTRAINT fk_emp_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_emp_role FOREIGN KEY(role_id) REFERENCES roles (role_id), 
	UNIQUE (email)
);

CREATE TABLE ingredients (
	ingredient_id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	unit VARCHAR(20) NOT NULL, 
	qty_in_stock NUMERIC(12, 3) CONSTRAINT chk_ingredient_qty CHECK (qty_in_stock >= 0), 
	reorder_level NUMERIC(12, 3), 
	cost_per_unit_cents INTEGER, 
	image_path VARCHAR(255), 
	branch_id INTEGER, 
	is_active SMALLINT, 
	default_supplier_id INTEGER, 
	PRIMARY KEY (ingredient_id), 
	CONSTRAINT fk_ingredient_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_ingredient_supplier FOREIGN KEY(default_supplier_id) REFERENCES suppliers (supplier_id)
);

CREATE TABLE kds_stations (
	station_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	name VARCHAR(50) NOT NULL, 
	is_active SMALLINT, 
	PRIMARY KEY (station_id), 
	CONSTRAINT fk_kds_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id)
);

CREATE TABLE menu_items (
	item_id INTEGER NOT NULL AUTO_INCREMENT, 
	category_id INTEGER, 
	name VARCHAR(150) NOT NULL, 
	description VARCHAR(500), 
	price_cents INTEGER NOT NULL CONSTRAINT chk_menuitem_price CHECK (price_cents >= 0), 
	tax_pct NUMERIC(5, 2), 
	is_available SMALLINT, 
	is_available_manual SMALLINT DEFAULT '1', 
	is_active SMALLINT, 
	image_path VARCHAR(255), 
	branch_id INTEGER, 
	discount INTEGER DEFAULT '0', 
	created_at DATETIME, 
	PRIMARY KEY (item_id), 
	CONSTRAINT fk_menuitem_category FOREIGN KEY(category_id) REFERENCES categories (category_id), 
	CONSTRAINT fk_menuitem_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id)
);

CREATE TABLE offline_sync_logs (
	sync_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	client_uuid VARCHAR(36) NOT NULL, 
	payload_json TEXT, 
	sync_status VARCHAR(15) CONSTRAINT chk_offsync_status CHECK (sync_status IN ('pending','synced','failed','duplicate')), 
	created_at DATETIME, 
	synced_at DATETIME, 
	PRIMARY KEY (sync_id), 
	CONSTRAINT fk_offsync_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	UNIQUE (client_uuid)
);

CREATE TABLE printer_configs (
	printer_config_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	printer_role VARCHAR(20) CONSTRAINT chk_printer_role CHECK (printer_role IN ('kitchen','receipt','bar')), 
	name VARCHAR(100), 
	ip_address VARCHAR(45), 
	port INTEGER, 
	profile VARCHAR(50), 
	is_enabled SMALLINT, 
	created_at DATETIME, 
	PRIMARY KEY (printer_config_id), 
	CONSTRAINT fk_printer_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id)
);

CREATE TABLE restaurant_tables (
	table_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	table_number VARCHAR(10) NOT NULL, 
	capacity INTEGER, 
	status VARCHAR(15) CONSTRAINT chk_table_status CHECK (status IN ('available','occupied','reserved','cleaning')), 
	is_active SMALLINT NOT NULL, 
	location VARCHAR(50), 
	PRIMARY KEY (table_id), 
	CONSTRAINT uq_branch_table UNIQUE (branch_id, table_number), 
	CONSTRAINT fk_table_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id)
);

CREATE TABLE role_permissions (
	role_id INTEGER NOT NULL, 
	permission_id INTEGER NOT NULL, 
	PRIMARY KEY (role_id, permission_id), 
	CONSTRAINT fk_rp_role FOREIGN KEY(role_id) REFERENCES roles (role_id) ON DELETE CASCADE, 
	CONSTRAINT fk_rp_permission FOREIGN KEY(permission_id) REFERENCES permissions (permission_id) ON DELETE CASCADE
);

CREATE TABLE email_verifications (
	verify_id INTEGER NOT NULL AUTO_INCREMENT, 
	employee_id INTEGER, 
	token VARCHAR(255) NOT NULL, 
	token_type VARCHAR(20) CONSTRAINT chk_emailver_type CHECK (token_type IN ('verify_email','reset_password','invite')), 
	is_used SMALLINT CONSTRAINT chk_emailver_used CHECK (is_used IN (0,1)), 
	expires_at DATETIME NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (verify_id), 
	CONSTRAINT fk_emailver_employee FOREIGN KEY(employee_id) REFERENCES employees (employee_id), 
	UNIQUE (token)
);

CREATE TABLE inventory_count_sessions (
	session_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	session_name VARCHAR(100), 
	started_by INTEGER, 
	started_at DATETIME, 
	completed_at DATETIME, 
	status VARCHAR(15) CONSTRAINT chk_invsession_status CHECK (status IN ('open','completed','cancelled')), 
	PRIMARY KEY (session_id), 
	CONSTRAINT fk_invsession_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_invsession_emp FOREIGN KEY(started_by) REFERENCES employees (employee_id)
);

CREATE TABLE modifiers (
	modifier_id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	price_cents INTEGER, 
	group_name VARCHAR(50), 
	modifier_type VARCHAR(10) CONSTRAINT chk_modifier_type CHECK (modifier_type IN ('add','remove','adjust')), 
	display_order INTEGER, 
	is_active SMALLINT, 
	ingredient_id INTEGER, 
	qty_used NUMERIC(10, 4), 
	PRIMARY KEY (modifier_id), 
	CONSTRAINT fk_modifier_ingredient FOREIGN KEY(ingredient_id) REFERENCES ingredients (ingredient_id)
);

CREATE TABLE print_logs (
	print_log_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	printer_config_id INTEGER, 
	reference_type VARCHAR(30), 
	reference_id INTEGER, 
	status VARCHAR(15) CONSTRAINT chk_printlog_status CHECK (status IN ('queued','sent','failed')), 
	error_message VARCHAR(500), 
	created_at DATETIME, 
	sent_at DATETIME, 
	PRIMARY KEY (print_log_id), 
	CONSTRAINT fk_printlog_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_printlog_printer FOREIGN KEY(printer_config_id) REFERENCES printer_configs (printer_config_id)
);

CREATE TABLE promo_codes (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	code VARCHAR(50) NOT NULL, 
	description VARCHAR(255), 
	discount_type VARCHAR(10) NOT NULL CONSTRAINT chk_promo_discount_type CHECK (discount_type IN ('percent','fixed')), 
	discount_value NUMERIC(10, 2) NOT NULL, 
	min_order_cents INTEGER, 
	starts_at DATETIME, 
	ends_at DATETIME, 
	max_total_uses INTEGER, 
	max_uses_per_customer INTEGER, 
	total_uses INTEGER NOT NULL, 
	is_active BOOL NOT NULL, 
	branch_id INTEGER, 
	created_by INTEGER NOT NULL, 
	created_at DATETIME, 
	updated_at DATETIME, 
	last_used_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (code), 
	CONSTRAINT fk_promo_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_promo_creator FOREIGN KEY(created_by) REFERENCES employees (employee_id)
);

CREATE TABLE purchase_orders (
	purchase_order_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	supplier_id INTEGER, 
	po_number VARCHAR(30) NOT NULL, 
	status VARCHAR(30), 
	ordered_at DATETIME, 
	expected_at DATETIME, 
	received_at DATETIME, 
	created_by INTEGER, 
	created_at DATETIME, 
	approved_by INTEGER, 
	approved_at DATETIME, 
	received_by INTEGER, 
	invoice_ref VARCHAR(100), 
	notes TEXT, 
	PRIMARY KEY (purchase_order_id), 
	CONSTRAINT fk_po_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_po_supplier FOREIGN KEY(supplier_id) REFERENCES suppliers (supplier_id), 
	UNIQUE (po_number), 
	CONSTRAINT fk_po_creator FOREIGN KEY(created_by) REFERENCES employees (employee_id), 
	CONSTRAINT fk_po_approver FOREIGN KEY(approved_by) REFERENCES employees (employee_id), 
	CONSTRAINT fk_po_receiver FOREIGN KEY(received_by) REFERENCES employees (employee_id)
);

CREATE TABLE recipe_versions (
	version_id INTEGER NOT NULL AUTO_INCREMENT, 
	item_id INTEGER NOT NULL, 
	version_number INTEGER NOT NULL, 
	effective_from DATETIME NOT NULL, 
	effective_to DATETIME, 
	created_by INTEGER, 
	PRIMARY KEY (version_id), 
	CONSTRAINT fk_rv_menuitem FOREIGN KEY(item_id) REFERENCES menu_items (item_id) ON DELETE CASCADE, 
	CONSTRAINT fk_rv_creator FOREIGN KEY(created_by) REFERENCES employees (employee_id) ON DELETE SET NULL
);

CREATE TABLE reservations (
	reservation_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	table_id INTEGER, 
	customer_name VARCHAR(100) NOT NULL, 
	customer_email VARCHAR(255), 
	customer_phone VARCHAR(20), 
	party_size INTEGER NOT NULL, 
	reserved_at DATETIME NOT NULL, 
	status VARCHAR(15) CONSTRAINT chk_res_status CHECK (status IN ('pending','confirmed','seated','cancelled','no_show')), 
	customer_id INTEGER, 
	notes VARCHAR(500), 
	created_at DATETIME, 
	PRIMARY KEY (reservation_id), 
	CONSTRAINT fk_res_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_res_table FOREIGN KEY(table_id) REFERENCES restaurant_tables (table_id), 
	CONSTRAINT fk_res_customer FOREIGN KEY(customer_id) REFERENCES customers (customer_id)
);

CREATE TABLE scheduled_promotions (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	description VARCHAR(255), 
	discount_type VARCHAR(10) NOT NULL CONSTRAINT chk_sched_discount_type CHECK (discount_type IN ('percent','fixed')), 
	discount_value NUMERIC(10, 2) NOT NULL, 
	applies_to_type VARCHAR(15) NOT NULL CONSTRAINT chk_sched_applies_to CHECK (applies_to_type IN ('item','category','order')), 
	item_id INTEGER, 
	category_id INTEGER, 
	start_date DATE NOT NULL, 
	end_date DATE NOT NULL, 
	start_time TIME, 
	end_time TIME, 
	days_of_week VARCHAR(100), 
	is_active BOOL NOT NULL, 
	branch_id INTEGER, 
	created_by INTEGER NOT NULL, 
	created_at DATETIME, 
	updated_at DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_sched_item FOREIGN KEY(item_id) REFERENCES menu_items (item_id), 
	CONSTRAINT fk_sched_category FOREIGN KEY(category_id) REFERENCES categories (category_id), 
	CONSTRAINT fk_sched_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_sched_creator FOREIGN KEY(created_by) REFERENCES employees (employee_id)
);

CREATE TABLE stock_batches (
	batch_id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER, 
	qty_received NUMERIC(12, 3) NOT NULL, 
	qty_remaining NUMERIC(12, 3) NOT NULL, 
	cost_per_unit_cents INTEGER NOT NULL, 
	received_at DATETIME, 
	expiry_date DATETIME, 
	supplier_ref VARCHAR(100), 
	notes VARCHAR(255), 
	PRIMARY KEY (batch_id), 
	CONSTRAINT fk_stockbatch_ingredient FOREIGN KEY(ingredient_id) REFERENCES ingredients (ingredient_id)
);

CREATE TABLE supplier_price_history (
	supplier_price_history_id INTEGER NOT NULL AUTO_INCREMENT, 
	supplier_id INTEGER, 
	ingredient_id INTEGER, 
	unit_cost_cents INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (supplier_price_history_id), 
	CONSTRAINT fk_sph_supplier FOREIGN KEY(supplier_id) REFERENCES suppliers (supplier_id), 
	CONSTRAINT fk_sph_ingredient FOREIGN KEY(ingredient_id) REFERENCES ingredients (ingredient_id)
);

CREATE TABLE user_sessions (
	session_id INTEGER NOT NULL AUTO_INCREMENT, 
	employee_id INTEGER, 
	session_token VARCHAR(255) NOT NULL, 
	ip_address VARCHAR(45), 
	user_agent VARCHAR(500), 
	created_at DATETIME, 
	expires_at DATETIME NOT NULL, 
	is_revoked SMALLINT CONSTRAINT chk_session_revoked CHECK (is_revoked IN (0,1)), 
	PRIMARY KEY (session_id), 
	CONSTRAINT fk_usersession_employee FOREIGN KEY(employee_id) REFERENCES employees (employee_id), 
	UNIQUE (session_token)
);

CREATE TABLE waste_logs (
	waste_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	ingredient_id INTEGER, 
	qty NUMERIC(12, 3) NOT NULL, 
	unit_cost_cents INTEGER, 
	reason VARCHAR(255), 
	recorded_by INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (waste_id), 
	CONSTRAINT fk_wastelog_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_wastelog_ingredient FOREIGN KEY(ingredient_id) REFERENCES ingredients (ingredient_id), 
	CONSTRAINT fk_wastelog_emp FOREIGN KEY(recorded_by) REFERENCES employees (employee_id)
);

CREATE TABLE inventory_count_items (
	count_item_id INTEGER NOT NULL AUTO_INCREMENT, 
	session_id INTEGER, 
	ingredient_id INTEGER, 
	system_qty NUMERIC(12, 3), 
	counted_qty NUMERIC(12, 3), 
	variance_qty NUMERIC(12, 3), 
	variance_cost_cents INTEGER, 
	PRIMARY KEY (count_item_id), 
	CONSTRAINT fk_invitem_session FOREIGN KEY(session_id) REFERENCES inventory_count_sessions (session_id), 
	CONSTRAINT fk_invitem_ingredient FOREIGN KEY(ingredient_id) REFERENCES ingredients (ingredient_id)
);

CREATE TABLE item_ingredients (
	version_id INTEGER NOT NULL, 
	ingredient_id INTEGER NOT NULL, 
	qty_used NUMERIC(10, 4) NOT NULL CONSTRAINT chk_ii_qty_used CHECK (qty_used > 0), 
	CONSTRAINT pk_item_ingredients PRIMARY KEY (version_id, ingredient_id), 
	CONSTRAINT fk_ii_recipeversion FOREIGN KEY(version_id) REFERENCES recipe_versions (version_id) ON DELETE CASCADE, 
	CONSTRAINT fk_ii_ingredient FOREIGN KEY(ingredient_id) REFERENCES ingredients (ingredient_id)
);

CREATE TABLE menu_item_modifiers (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	item_id INTEGER NOT NULL, 
	modifier_id INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_item_modifier UNIQUE (item_id, modifier_id), 
	CONSTRAINT fk_mim_item FOREIGN KEY(item_id) REFERENCES menu_items (item_id) ON DELETE CASCADE, 
	CONSTRAINT fk_mim_modifier FOREIGN KEY(modifier_id) REFERENCES modifiers (modifier_id) ON DELETE CASCADE
);

CREATE TABLE orders (
	order_id INTEGER NOT NULL AUTO_INCREMENT, 
	branch_id INTEGER, 
	table_id INTEGER, 
	employee_id INTEGER, 
	order_type VARCHAR(15) CONSTRAINT chk_order_type CHECK (order_type IN ('dine_in','takeaway','delivery')), 
	status VARCHAR(20) CONSTRAINT chk_order_status CHECK (status IN ('open','confirmed','served','paid','cancelled','void')), 
	pax INTEGER, 
	discount_cents INTEGER, 
	notes VARCHAR(500), 
	seat_count INTEGER, 
	customer_id INTEGER, 
	version INTEGER NOT NULL, 
	opened_at DATETIME, 
	closed_at DATETIME, 
	ingredient_cost_cents INTEGER, 
	promo_code_id INTEGER, 
	PRIMARY KEY (order_id), 
	CONSTRAINT fk_order_branch FOREIGN KEY(branch_id) REFERENCES branches (branch_id), 
	CONSTRAINT fk_order_table FOREIGN KEY(table_id) REFERENCES restaurant_tables (table_id), 
	CONSTRAINT fk_order_employee FOREIGN KEY(employee_id) REFERENCES employees (employee_id), 
	CONSTRAINT fk_order_customer FOREIGN KEY(customer_id) REFERENCES customers (customer_id), 
	FOREIGN KEY(promo_code_id) REFERENCES promo_codes (id)
);

CREATE TABLE purchase_order_items (
	purchase_order_item_id INTEGER NOT NULL AUTO_INCREMENT, 
	purchase_order_id INTEGER, 
	ingredient_id INTEGER, 
	ordered_qty NUMERIC(12, 3) NOT NULL, 
	received_qty NUMERIC(12, 3), 
	unit_cost_cents INTEGER NOT NULL, 
	line_total_cents INTEGER NOT NULL, 
	notes VARCHAR(255), 
	PRIMARY KEY (purchase_order_item_id), 
	CONSTRAINT fk_poi_po FOREIGN KEY(purchase_order_id) REFERENCES purchase_orders (purchase_order_id), 
	CONSTRAINT fk_poi_ingredient FOREIGN KEY(ingredient_id) REFERENCES ingredients (ingredient_id)
);

CREATE TABLE delivery_orders (
	delivery_order_id INTEGER NOT NULL AUTO_INCREMENT, 
	order_id INTEGER, 
	external_order_id VARCHAR(100) NOT NULL, 
	platform VARCHAR(50) NOT NULL, 
	customer_name VARCHAR(150), 
	customer_phone VARCHAR(30), 
	delivery_address VARCHAR(500), 
	driver_name VARCHAR(150), 
	driver_phone VARCHAR(30), 
	delivery_fee_cents INTEGER, 
	raw_payload TEXT, 
	sync_status VARCHAR(20) CONSTRAINT chk_delivery_sync_status CHECK (sync_status IN ('pending','synced','failed')), 
	sync_error TEXT, 
	created_at DATETIME, 
	updated_at DATETIME, 
	PRIMARY KEY (delivery_order_id), 
	CONSTRAINT fk_delivery_order FOREIGN KEY(order_id) REFERENCES orders (order_id) ON DELETE CASCADE
);

CREATE TABLE loyalty_transactions (
	transaction_id INTEGER NOT NULL AUTO_INCREMENT, 
	customer_id INTEGER, 
	order_id INTEGER, 
	points_earned INTEGER, 
	points_redeemed INTEGER, 
	points_balance_after INTEGER, 
	reason VARCHAR(50), 
	created_at DATETIME, 
	PRIMARY KEY (transaction_id), 
	CONSTRAINT fk_loyaltytx_customer FOREIGN KEY(customer_id) REFERENCES customers (customer_id), 
	CONSTRAINT fk_loyaltytx_order FOREIGN KEY(order_id) REFERENCES orders (order_id)
);

CREATE TABLE order_items (
	order_item_id INTEGER NOT NULL AUTO_INCREMENT, 
	order_id INTEGER, 
	item_id INTEGER, 
	quantity INTEGER CONSTRAINT chk_oi_quantity CHECK (quantity > 0), 
	unit_price_cents INTEGER NOT NULL, 
	discount_cents INTEGER, 
	original_unit_price_cents INTEGER, 
	discounted_unit_price_cents INTEGER, 
	notes VARCHAR(255), 
	seat_number INTEGER, 
	status VARCHAR(15) CONSTRAINT chk_oi_status CHECK (status IN ('pending','kitchen','preparing','ready','served','cancelled')), 
	sent_at DATETIME, 
	started_at DATETIME, 
	ready_at DATETIME, 
	served_at DATETIME, 
	ingredient_cost_cents INTEGER NOT NULL, 
	PRIMARY KEY (order_item_id), 
	CONSTRAINT fk_oi_order FOREIGN KEY(order_id) REFERENCES orders (order_id), 
	CONSTRAINT fk_oi_item FOREIGN KEY(item_id) REFERENCES menu_items (item_id)
);

CREATE TABLE payments (
	payment_id INTEGER NOT NULL AUTO_INCREMENT, 
	order_id INTEGER, 
	employee_id INTEGER, 
	method VARCHAR(20) CONSTRAINT chk_payment_method CHECK (method IN ('cash','card','qr_code','voucher','split')), 
	amount_cents INTEGER NOT NULL CONSTRAINT chk_payment_amount CHECK (amount_cents > 0), 
	tendered_cents INTEGER, 
	change_cents INTEGER, 
	reference_no VARCHAR(100), 
	split_reference_id INTEGER, 
	paid_at DATETIME, 
	is_voided SMALLINT, 
	PRIMARY KEY (payment_id), 
	CONSTRAINT fk_payment_order FOREIGN KEY(order_id) REFERENCES orders (order_id), 
	CONSTRAINT fk_payment_employee FOREIGN KEY(employee_id) REFERENCES employees (employee_id), 
	CONSTRAINT fk_payment_split FOREIGN KEY(split_reference_id) REFERENCES payments (payment_id)
);

CREATE TABLE kds_logs (
	kds_log_id INTEGER NOT NULL AUTO_INCREMENT, 
	order_item_id INTEGER, 
	station_id INTEGER, 
	displayed_at DATETIME, 
	mitigation_time_minutes INTEGER, 
	PRIMARY KEY (kds_log_id), 
	CONSTRAINT fk_kdslog_oi FOREIGN KEY(order_item_id) REFERENCES order_items (order_item_id), 
	CONSTRAINT fk_kdslog_station FOREIGN KEY(station_id) REFERENCES kds_stations (station_id)
);

CREATE TABLE order_item_modifiers (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	order_item_id INTEGER NOT NULL, 
	modifier_id INTEGER, 
	modifier_name VARCHAR(100) NOT NULL, 
	price_cents INTEGER, 
	PRIMARY KEY (id), 
	CONSTRAINT fk_oim_orderitem FOREIGN KEY(order_item_id) REFERENCES order_items (order_item_id) ON DELETE CASCADE, 
	CONSTRAINT fk_oim_modifier FOREIGN KEY(modifier_id) REFERENCES modifiers (modifier_id)
);

