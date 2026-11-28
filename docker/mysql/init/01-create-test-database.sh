#!/bin/bash
set -eu

test_db="${TEST_DB_NAME:-superagent_test}"

mysql --protocol=socket -uroot -p"${MYSQL_ROOT_PASSWORD}" <<SQL
CREATE DATABASE IF NOT EXISTS \`${test_db}\`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
GRANT ALL PRIVILEGES ON \`${test_db}\`.* TO '${MYSQL_USER}'@'%';
FLUSH PRIVILEGES;
SQL
