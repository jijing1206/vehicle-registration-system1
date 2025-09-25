from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import sqlite3
from datetime import datetime, timedelta
import os
import secrets
import pandas as pd
from io import BytesIO
from flask import send_file

app = Flask(__name__)
app.secret_key = secrets.token_hex(16)  # 用于会话安全

# 简单的密码验证（您可以修改这个密码）
ADMIN_PASSWORD = "admin123"

# 数据库初始化
def init_db():
    conn = sqlite3.connect('vehicle.db')
    c = conn.cursor()
    
    # 创建车辆登记表 - 增加12个字段
    c.execute('''
        CREATE TABLE IF NOT EXISTS registrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            field1_plate_number TEXT NOT NULL,      -- 1.车牌
            field2_vehicle_color TEXT NOT NULL,     -- 2.车辆颜色
            field3_company TEXT NOT NULL,           -- 3.所属公司
            field4_owner_name TEXT NOT NULL,        -- 4.姓名
            field5_id_number TEXT NOT NULL,         -- 5.身份证号
            field6_contact_phone TEXT NOT NULL,     -- 6.联系电话
            field7_application_date TEXT NOT NULL,  -- 7.申请日期
            field8_time_slot TEXT NOT NULL,         -- 8.申请时间段
            field9_reserved1 TEXT DEFAULT '',       -- 9.备用字段1
            field10_reserved2 TEXT DEFAULT '',      -- 10.备用字段2
            field11_reserved3 TEXT DEFAULT '',      -- 11.备用字段3
            field12_reserved4 TEXT DEFAULT '',      -- 12.备用字段4
            registration_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # 创建时间段配置表
    c.execute('''
        CREATE TABLE IF NOT EXISTS time_slots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slot_name TEXT NOT NULL UNIQUE,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            max_vehicles INTEGER DEFAULT 5,
            is_active INTEGER DEFAULT 1
        )
    ''')
    
    # 初始化默认时间段（可完全自定义）
    default_slots = [
        ('上午时段', '08:00', '12:00', 10),
        ('下午时段', '13:00', '17:00', 8),
        ('晚间时段', '18:00', '20:00', 5)
    ]
    
    for slot_name, start_time, end_time, max_vehicles in default_slots:
        c.execute('''
            INSERT OR IGNORE INTO time_slots (slot_name, start_time, end_time, max_vehicles) 
            VALUES (?, ?, ?, ?)
        ''', (slot_name, start_time, end_time, max_vehicles))
    
    conn.commit()
    conn.close()

# 检查管理员登录状态
def check_admin_login():
    return session.get('admin_logged_in') == True

# 获取所有可用时间段
def get_available_time_slots():
    conn = sqlite3.connect('vehicle.db')
    c = conn.cursor()
    c.execute('SELECT id, slot_name, start_time, end_time, max_vehicles FROM time_slots WHERE is_active = 1')
    slots = c.fetchall()
    conn.close()
    return slots

# 获取特定时间段的登记情况
def get_slot_registration_count(application_date, time_slot_id):
    conn = sqlite3.connect('vehicle.db')
    c = conn.cursor()
    c.execute('''
        SELECT COUNT(*) FROM registrations 
        WHERE field7_application_date = ? AND field8_time_slot = ?
    ''', (application_date, time_slot_id))
    count = c.fetchone()[0]
    conn.close()
    return count

@app.route('/')
def index():
    # 获取今天日期，格式化为YYYY-MM-DD
    today = datetime.now().strftime('%Y-%m-%d')
    
    # 获取所有可用时间段及其剩余车位
    time_slots = []
    available_slots = get_available_time_slots()
    
    for slot in available_slots:
        slot_id, slot_name, start_time, end_time, max_vehicles = slot
        current_count = get_slot_registration_count(today, slot_id)
        remaining = max(0, max_vehicles - current_count)
        
        time_slots.append({
            'id': slot_id,
            'name': slot_name,
            'time_range': f'{start_time}-{end_time}',
            'max_vehicles': max_vehicles,
            'current_count': current_count,
            'remaining': remaining
        })
    
    return render_template('index.html', 
                         today_date=today,
                         time_slots=time_slots)

@app.route('/api/check_availability')
def api_check_availability():
    date = request.args.get('date')
    time_slot_id = request.args.get('time_slot_id')
    
    if not date or not time_slot_id:
        return jsonify({'error': '参数缺失'})
    
    # 获取该时间段的最大车辆数
    conn = sqlite3.connect('vehicle.db')
    c = conn.cursor()
    c.execute('SELECT max_vehicles FROM time_slots WHERE id = ?', (time_slot_id,))
    result = c.fetchone()
    
    if not result:
        return jsonify({'error': '时间段不存在'})
    
    max_vehicles = result[0]
    current_count = get_slot_registration_count(date, time_slot_id)
    remaining = max(0, max_vehicles - current_count)
    
    conn.close()
    return jsonify({
        'max_vehicles': max_vehicles,
        'current_count': current_count,
        'remaining': remaining
    })

@app.route('/api/register', methods=['POST'])
def api_register():
    try:
        data = request.json
        
        # 验证所有必填字段
        required_fields = {
            'field1_plate_number': '车牌号码',
            'field2_vehicle_color': '车辆颜色', 
            'field3_company': '所属公司',
            'field4_owner_name': '姓名',
            'field5_id_number': '身份证号',
            'field6_contact_phone': '联系电话',
            'field7_application_date': '申请日期',
            'field8_time_slot': '申请时间段'
        }
        
        missing_fields = []
        for field, name in required_fields.items():
            if not data.get(field, '').strip():
                missing_fields.append(name)
        
        if missing_fields:
            return jsonify({'success': False, 'message': f'请填写以下必填字段：{", ".join(missing_fields)}'})
        
        # 检查车位是否已满
        availability = get_slot_registration_count(data['field7_application_date'], data['field8_time_slot'])
        conn = sqlite3.connect('vehicle.db')
        c = conn.cursor()
        c.execute('SELECT max_vehicles FROM time_slots WHERE id = ?', (data['field8_time_slot'],))
        max_vehicles = c.fetchone()[0]
        
        if availability >= max_vehicles:
            conn.close()
            return jsonify({'success': False, 'message': '该时间段车位已满'})
        
        # 检查车牌是否已登记（同一天同一时间段）
        c.execute('''
            SELECT id FROM registrations 
            WHERE field1_plate_number = ? AND field7_application_date = ? AND field8_time_slot = ?
        ''', (data['field1_plate_number'], data['field7_application_date'], data['field8_time_slot']))
        
        if c.fetchone():
            conn.close()
            return jsonify({'success': False, 'message': '该车牌已在相同日期和时间段登记'})
        
        # 插入登记信息
        c.execute('''
            INSERT INTO registrations (
                field1_plate_number, field2_vehicle_color, field3_company, 
                field4_owner_name, field5_id_number, field6_contact_phone,
                field7_application_date, field8_time_slot, field9_reserved1,
                field10_reserved2, field11_reserved3, field12_reserved4
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data['field1_plate_number'], data['field2_vehicle_color'], data['field3_company'],
            data['field4_owner_name'], data['field5_id_number'], data['field6_contact_phone'],
            data['field7_application_date'], data['field8_time_slot'], data.get('field9_reserved1', ''),
            data.get('field10_reserved2', ''), data.get('field11_reserved3', ''), data.get('field12_reserved4', '')
        ))
        
        conn.commit()
        conn.close()
        
        return jsonify({'success': True, 'message': '登记成功！'})
        
    except Exception as e:
        return jsonify({'success': False, 'message': f'系统错误：{str(e)}'})

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        password = request.form.get('password')
        if password == ADMIN_PASSWORD:
            session['admin_logged_in'] = True
            return redirect(url_for('admin'))
        else:
            return render_template('admin_login.html', error='密码错误')
    
    return render_template('admin_login.html')

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('admin_login'))

@app.route('/admin')
def admin():
    if not check_admin_login():
        return redirect(url_for('admin_login'))
    
    conn = sqlite3.connect('vehicle.db')
    c = conn.cursor()
    
    # 获取所有登记记录
    c.execute('''
        SELECT r.*, t.slot_name, t.max_vehicles 
        FROM registrations r 
        LEFT JOIN time_slots t ON r.field8_time_slot = t.id 
        ORDER BY r.registration_time DESC
    ''')
    records = c.fetchall()
    
    # 获取时间段配置 - 现在返回6个值，但模板只需要2个
    c.execute('SELECT slot_name, max_vehicles FROM time_slots ORDER BY start_time')
    slots_config_simple = c.fetchall()  # 只获取名称和最大车辆数
    
    # 获取完整的时间段配置用于编辑
    c.execute('SELECT id, slot_name, start_time, end_time, max_vehicles, is_active FROM time_slots ORDER BY start_time')
    slots_config_full = c.fetchall()
    
    # 获取今日各时间段统计
    today = datetime.now().strftime('%Y-%m-%d')
    time_slot_stats = []
    for slot in slots_config_full:
        slot_id, slot_name, start_time, end_time, max_vehicles, is_active = slot
        current_count = get_slot_registration_count(today, slot_id)
        time_slot_stats.append({
            'id': slot_id,
            'name': slot_name,
            'time_range': f'{start_time}-{end_time}',
            'max_vehicles': max_vehicles,
            'current_count': current_count,
            'remaining': max_vehicles - current_count,
            'is_active': is_active
        })
    
    conn.close()
    
    return render_template('admin.html', 
                         records=records, 
                         slots_config=slots_config_simple,  # 只传递2个值
                         slots_config_full=slots_config_full,  # 完整数据用于编辑
                         time_slot_stats=time_slot_stats,
                         today_date=today)

@app.route('/admin/update_slot', methods=['POST'])
def update_slot():
    if not check_admin_login():
        return jsonify({'success': False, 'message': '未登录'})
    
    try:
        # 获取表单数据
        slot_id = request.form.get('slot_id')
        slot_name = request.form.get('slot_name')
        start_time = request.form.get('start_time')
        end_time = request.form.get('end_time')
        max_vehicles = request.form.get('max_vehicles')
        is_active = request.form.get('is_active')
        
        print(f"收到更新请求: slot_id={slot_id}, max_vehicles={max_vehicles}, is_active={is_active}")  # 调试信息
        
        # 验证必要参数
        if not slot_id:
            return jsonify({'success': False, 'message': '缺少时间段ID'})
        
        # 转换数据类型
        max_vehicles = int(max_vehicles) if max_vehicles else 5
        is_active = 1 if is_active == 'on' else 0
        
        conn = sqlite3.connect('vehicle.db')
        c = conn.cursor()
        
        # 检查是更新现有时间段还是添加新时间段
        if slot_id == 'new':
            # 添加新时间段
            if not slot_name or not start_time or not end_time:
                return jsonify({'success': False, 'message': '新时间段需要名称和时间范围'})
            
            c.execute('''
                INSERT INTO time_slots (slot_name, start_time, end_time, max_vehicles, is_active)
                VALUES (?, ?, ?, ?, ?)
            ''', (slot_name, start_time, end_time, max_vehicles, is_active))
            message = '添加成功'
        else:
            # 更新现有时间段
            c.execute('''
                UPDATE time_slots 
                SET max_vehicles=?, is_active=?
                WHERE id=?
            ''', (max_vehicles, is_active, slot_id))
            message = '更新成功'
        
        conn.commit()
        conn.close()
        
        return jsonify({'success': True, 'message': message})
        
    except Exception as e:
        print(f"更新时间段错误: {str(e)}")  # 调试信息
        return jsonify({'success': False, 'message': f'更新失败: {str(e)}'})

@app.route('/admin/delete_slot', methods=['POST'])
def delete_slot():
    if not check_admin_login():
        return jsonify({'success': False, 'message': '未登录'})
    
    try:
        slot_id = request.form.get('slot_id')
        print(f"收到删除请求: slot_id={slot_id}")  # 调试信息
        
        if not slot_id:
            return jsonify({'success': False, 'message': '缺少时间段ID'})
        
        conn = sqlite3.connect('vehicle.db')
        c = conn.cursor()
        
        # 检查该时间段是否有登记记录
        c.execute('SELECT COUNT(*) FROM registrations WHERE field8_time_slot = ?', (slot_id,))
        count = c.fetchone()[0]
        
        if count > 0:
            conn.close()
            return jsonify({'success': False, 'message': '该时间段已有登记记录，无法删除'})
        
        # 删除时间段
        c.execute('DELETE FROM time_slots WHERE id = ?', (slot_id,))
        conn.commit()
        conn.close()
        
        return jsonify({'success': True, 'message': '删除成功'})
        
    except Exception as e:
        print(f"删除时间段错误: {str(e)}")  # 调试信息
        return jsonify({'success': False, 'message': f'删除失败: {str(e)}'})

@app.route('/admin/export/excel')
def export_excel():
    if not check_admin_login():
        return redirect(url_for('admin_login'))
    
    conn = sqlite3.connect('vehicle.db')
    
    # 读取数据
    query = '''
        SELECT 
            field1_plate_number as 车牌号码,
            field2_vehicle_color as 车辆颜色,
            field3_company as 所属公司,
            field4_owner_name as 姓名,
            field5_id_number as 身份证号,
            field6_contact_phone as 联系电话,
            field7_application_date as 申请日期,
            t.slot_name as 申请时间段,
            field9_reserved1 as 备用字段1,
            field10_reserved2 as 备用字段2,
            field11_reserved3 as 备用字段3,
            field12_reserved4 as 备用字段4,
            registration_time as 登记时间
        FROM registrations r
        LEFT JOIN time_slots t ON r.field8_time_slot = t.id
        ORDER BY registration_time DESC
    '''
    
    df = pd.read_sql_query(query, conn)
    conn.close()
    
    # 创建Excel文件
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, sheet_name='车辆登记数据', index=False)
    
    output.seek(0)
    
    return send_file(output, 
                    download_name=f'vehicle_registration_{datetime.now().strftime("%Y%m%d_%H%M")}.xlsx',
                    as_attachment=True, 
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.route('/admin/export/csv')
def export_csv():
    if not check_admin_login():
        return redirect(url_for('admin_login'))
    
    conn = sqlite3.connect('vehicle.db')
    
    # 读取数据
    query = '''
        SELECT 
            field1_plate_number as 车牌号码,
            field2_vehicle_color as 车辆颜色,
            field3_company as 所属公司,
            field4_owner_name as 姓名,
            field5_id_number as 身份证号,
            field6_contact_phone as 联系电话,
            field7_application_date as 申请日期,
            t.slot_name as 申请时间段,
            registration_time as 登记时间
        FROM registrations r
        LEFT JOIN time_slots t ON r.field8_time_slot = t.id
        ORDER BY registration_time DESC
    '''
    
    df = pd.read_sql_query(query, conn)
    conn.close()
    
    # 创建CSV文件
    output = BytesIO()
    df.to_csv(output, index=False, encoding='utf-8-sig')
    output.seek(0)
    
    return send_file(output, 
                    download_name=f'vehicle_registration_{datetime.now().strftime("%Y%m%d_%H%M")}.csv',
                    as_attachment=True, 
                    mimetype='text/csv')

if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', 5000))  # 使用Render提供的端口
    app.run(host='0.0.0.0', port=port, debug=False)  # 生产环境关闭debug模式