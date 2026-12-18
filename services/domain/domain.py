import re

from services.domain.tmp import a


def parse_copy_line(line):
    match = re.match(r'COPY\s+(\w+)\s*\(([^)]+)\)\s+FROM\s+stdin;', line)
    if not match:
        return None, None
    table = match.group(1)
    columns = [col.strip() for col in match.group(2).split(',')]
    return table, columns

def convert_value(val):
    if val == '\\N':
        return 'NULL'
    # Экранируем одинарные кавычки внутри строки
    return f"'{val.replace(chr(39), chr(39)+chr(39))}'"

def main():
    lines = a.split('\n')

    output_path = input("Введите путь для сохранения INSERT-файла (по умолчанию insert_output.sql): ").strip()
    if not output_path:
        output_path = "insert_output.sql"

    table = None
    columns = None
    inserts = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith('COPY'):
            table, columns = parse_copy_line(line)
            if table is None:
                print(f"Предупреждение: не удалось разобрать COPY: {line}")
                i += 1
                continue
            i += 1
            while i < len(lines):
                data_line = lines[i].strip()
                if data_line == '\\.':
                    break
                if data_line == '':
                    i += 1
                    continue
                values = data_line.split('\t')
                sql_values = [convert_value(v) for v in values]
                insert_stmt = f"INSERT INTO {table} ({', '.join(columns or [])}) VALUES ({', '.join(sql_values)});"
                inserts.append(insert_stmt)
                i += 1
        else:
            i += 1

    with open(output_path, 'w', encoding='utf-8') as f_out:
        f_out.write('\n'.join(inserts))

    print(f"Готово! Сгенерировано {len(inserts)} INSERT-строк в файл {output_path}")

if __name__ == '__main__':
    main()