import os.path
import sqlite3

from server.app.core_tool.core.global_params import DATA_PATH

account_data_db=os.path.join(DATA_PATH,'account_data.db')
class AccountData:
    def __init__(self, name, bz, year, month, day, type, money):
        self.name = name  # 账目类型
        self.bz = bz  # 备注
        self.year = year
        self.month = month
        self.day = day
        self.type = type  # 1: 收入, 0: 支出
        self.money = money

def init_db():
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()
    cursor.execute('''CREATE TABLE IF NOT EXISTS account_data (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT,
                        bz TEXT,
                        time TEXT,
                        year INTEGER,
                        month INTEGER,
                        day INTEGER,
                        type INTEGER,
                        money REAL)''')
    conn.commit()
    conn.close()


def insert_account_record(account_data):
    """
    上传账目数据到SQLite数据库
    :param account_data: 字典格式的账目数据
    """
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()

    # 构建时间字符串 YYYY-MM-DD
    time_str = f"{account_data['year']}-{account_data['month']:02d}-{account_data['day']:02d}"

    try:
        cursor.execute('''INSERT INTO account_data 
                        (name, bz, time, year, month, day, type, money)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                       (account_data['name'],  # 账目类型
                        account_data.get('bz', ''),  # 备注，如果没有则为空字符串
                        time_str,  # 合并后的时间字符串
                        account_data['year'],  # 年
                        account_data['month'],  # 月
                        account_data['day'],  # 日
                        account_data['type'],  # 收入1/支出0
                        account_data['money']))  # 金额
        conn.commit()
        return True
    except Exception as e:
        print(f"插入数据失败: {e}")
        return False
    finally:
        conn.close()


def get_account_record(conditions=None):
    """查询账目记录"""
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()
    try:
        if conditions:
            # 根据条件构建WHERE子句
            where_clause = " AND ".join([f"{k} = ?" for k in conditions.keys()])
            query = f"SELECT * FROM account_data WHERE {where_clause}"
            cursor.execute(query, list(conditions.values()))
        else:
            cursor.execute("SELECT * FROM account_data")
        return cursor.fetchall()
    finally:
        conn.close()


def get_account_records_by_range(start_date, end_date):
    """获取指定日期范围内的账目明细，返回结构化结果。"""
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            SELECT id, name, bz, time, year, month, day, type, money
            FROM account_data
            WHERE time BETWEEN ? AND ?
            ORDER BY time ASC, id ASC
            """,
            (start_date, end_date),
        )
        rows = cursor.fetchall()
        records = []
        for row in rows:
            record_id, name, note, time_text, year, month, day, record_type, money = row
            records.append(
                {
                    "id": record_id,
                    "category": name,
                    "note": note or "",
                    "time": time_text,
                    "year": year,
                    "month": month,
                    "day": day,
                    "type": int(record_type),
                    "direction": "income" if int(record_type) == 1 else "expense",
                    "amount": float(money or 0),
                }
            )
        return records
    finally:
        conn.close()


def update_account_record(record_id, update_data):
    """更新账目记录"""
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()
    try:
        set_clause = ", ".join([f"{k} = ?" for k in update_data.keys()])
        query = f"UPDATE account_data SET {set_clause} WHERE id = ?"
        values = list(update_data.values()) + [record_id]
        cursor.execute(query, values)
        conn.commit()
        return True
    except Exception as e:
        print(f"更新数据失败: {e}")
        return False
    finally:
        conn.close()
# 删除账目记录
def delete_account_record(record_id):
    try:
        conn = sqlite3.connect(account_data_db)
        cursor = conn.cursor()

        cursor.execute("DELETE FROM account_data WHERE id = ?", (record_id,))
        conn.commit()
        deleted = cursor.rowcount > 0
        conn.close()
        return deleted
    except Exception as e:
        print(f"删除账目记录失败: {e}")
        return False
def get_category_summary(start_date, end_date):
    """获取类别统计汇总"""
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT 
                name,
                SUM(CASE WHEN type = 1 THEN money ELSE 0 END) as income,
                SUM(CASE WHEN type = 0 THEN money ELSE 0 END) as expense
            FROM account_data 
            WHERE time BETWEEN ? AND ?
            GROUP BY name
        """, (start_date, end_date))
        
        categories = []
        for row in cursor.fetchall():
            category, income, expense = row
            if income > 0:
                categories.append({
                    'name': f'{category}-收入',
                    'value': income,
                    'itemStyle': {'color': '#6ab3ff'}
                })
            if expense > 0:
                categories.append({
                    'name': f'{category}-支出',
                    'value': expense,
                    'itemStyle': {'color': '#ff7875'}
                })
        
        return {'categories': categories}
    finally:
        conn.close()

def analyze_monthly_expenses(year=None, month=None):
    """
    分析月度支出情况
    返回：
    {
        'total_expense': 总支出,
        'total_income': 总收入,
        'categories': {
            '类别1': {'expense': 支出总额, 'income': 收入总额},
            '类别2': {'expense': 支出总额, 'income': 收入总额},
            ...
        }
    }
    """
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()
    try:
        # 构建查询条件
        conditions = []
        params = []
        if year:
            conditions.append("year = ?")
            params.append(year)
        if month:
            conditions.append("month = ?")
            params.append(month)

        where_clause = " AND ".join(conditions) if conditions else "1"
        query = f"SELECT name, type, money FROM account_data WHERE {where_clause}"

        cursor.execute(query, params)
        records = cursor.fetchall()

        # 统计结果
        result = {
            'total_expense': 0,
            'total_income': 0,
            'categories': {}
        }

        for name, type_, money in records:
            if name not in result['categories']:
                result['categories'][name] = {'expense': 0, 'income': 0}

            if type_ == 1:  # 收入
                result['categories'][name]['income'] += money
                result['total_income'] += money
            else:  # 支出
                result['categories'][name]['expense'] += money
                result['total_expense'] += money

        return result
    finally:
        conn.close()


def get_account_statistics(start_date, end_date):
    """获取指定日期范围的账目统计"""
    conn = sqlite3.connect(account_data_db)
    cursor = conn.cursor()
    try:
        # 获取总收支
        cursor.execute("""
            SELECT 
                SUM(CASE WHEN type = 1 THEN money ELSE 0 END) as total_income,
                SUM(CASE WHEN type = 0 THEN money ELSE 0 END) as total_expense,
                time,
                name
            FROM account_data 
            WHERE time BETWEEN ? AND ?
            GROUP BY time, name
            ORDER BY time
        """, (start_date, end_date))
        
        daily_stats = {}
        category_stats = {}
        
        for row in cursor.fetchall():
            income, expense, date, category = row
            
            # 按日期统计
            if date not in daily_stats:
                daily_stats[date] = {'income': 0, 'expense': 0}
            daily_stats[date]['income'] += income or 0
            daily_stats[date]['expense'] += expense or 0
            
            # 按类别统计
            if category not in category_stats:
                category_stats[category] = {'income': 0, 'expense': 0}
            category_stats[category]['income'] += income or 0
            category_stats[category]['expense'] += expense or 0
        
        # 计算总计
        total_income = sum(day['income'] for day in daily_stats.values())
        total_expense = sum(day['expense'] for day in daily_stats.values())
        
        return {
            'summary': {
                'total_income': total_income,
                'total_expense': total_expense,
                'net_amount': total_income - total_expense
            },
            'daily_stats': daily_stats,
            'category_stats': category_stats
        }
    finally:
        conn.close()
init_db()



if __name__=='__main__':

    account_records = [
        {"date": "2025-03-01", "type": "支出", "category": "餐饮", "amount": 28.5, "note": "早餐"},
        {"date": "2025-03-02", "type": "收入", "category": "工资", "amount": 8500, "note": "二月工资"},
        {"date": "2025-03-02", "type": "支出", "category": "房租", "amount": 2500, "note": "三月房租"},
        {"date": "2025-03-03", "type": "支出", "category": "水电", "amount": 180, "note": "电费"},
        {"date": "2025-03-03", "type": "支出", "category": "水电", "amount": 90, "note": "水费"},
        {"date": "2025-03-04", "type": "支出", "category": "网络", "amount": 120, "note": "宽带费"},
        {"date": "2025-03-05", "type": "支出", "category": "交通", "amount": 30, "note": "公交卡充值"},
        {"date": "2025-03-06", "type": "支出", "category": "餐饮", "amount": 48.9, "note": "晚餐"},
        {"date": "2025-03-07", "type": "收入", "category": "兼职", "amount": 800, "note": "设计任务"},
        {"date": "2025-03-08", "type": "支出", "category": "购物", "amount": 199.9, "note": "新鞋"},
        {"date": "2025-03-09", "type": "支出", "category": "学习", "amount": 129, "note": "编程书籍"},
        {"date": "2025-03-10", "type": "收入", "category": "投资收益", "amount": 1500, "note": "基金收益"},
        {"date": "2025-03-11", "type": "支出", "category": "医疗", "amount": 320, "note": "牙科检查"},
        {"date": "2025-03-12", "type": "支出", "category": "餐饮", "amount": 35, "note": "奶茶"},
        {"date": "2025-03-13", "type": "支出", "category": "娱乐", "amount": 78, "note": "KTV"},
        {"date": "2025-03-14", "type": "收入", "category": "红包", "amount": 300, "note": "朋友转账"},
        {"date": "2025-03-15", "type": "支出", "category": "购物", "amount": 89, "note": "日用品"},
        {"date": "2025-03-16", "type": "支出", "category": "数码", "amount": 2899, "note": "新手机"},
        {"date": "2025-03-17", "type": "支出", "category": "餐饮", "amount": 20, "note": "快餐"},
        {"date": "2025-03-18", "type": "支出", "category": "交通", "amount": 50, "note": "加油"},
        {"date": "2025-03-19", "type": "收入", "category": "奖金", "amount": 1000, "note": "月度奖金"},
        {"date": "2025-03-20", "type": "支出", "category": "娱乐", "amount": 99, "note": "游戏充值"},
        {"date": "2025-03-21", "type": "支出", "category": "餐饮", "amount": 75, "note": "火锅"},
        {"date": "2025-03-22", "type": "支出", "category": "学习", "amount": 199, "note": "在线课程"},
        {"date": "2025-03-23", "type": "支出", "category": "医疗", "amount": 500, "note": "体检"},
        {"date": "2025-03-24", "type": "支出", "category": "购物", "amount": 299, "note": "服装"},
        {"date": "2025-03-25", "type": "收入", "category": "投资收益", "amount": 2000, "note": "股票分红"},
        {"date": "2025-03-26", "type": "支出", "category": "餐饮", "amount": 39, "note": "烧烤"},
        {"date": "2025-03-27", "type": "收入", "category": "工资", "amount": 9000, "note": "三月工资"}
    ]
    for record in account_records:
        date_obj = datetime.strptime(record["date"], "%Y-%m-%d")
        account_data = AccountData(
            name=record["category"],
            bz=record["note"],
            year=date_obj.year,
            month=date_obj.month,
            day=date_obj.day,
            type=1 if record["type"] == "收入" else 0,
            money=record["amount"]
        )
        success = insert_account_record(account_data)
        if success:
            print(f"成功插入记录: {record}")
        else:
            print(f"失败: {record}")
