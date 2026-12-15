#!/bin/bash
set -euo pipefail
apt-get update
apt-get install -y nginx
cat > /var/www/html/index.html <<HTML
<!DOCTYPE html>
<html lang="en">
  <head><meta charset="utf-8"><title>AWS Platform Lab</title></head>
  <body>
    <h1>Launched by auto scaling</h1>
    <p>Served by $(hostname)</p>
  </body>
</html>
HTML