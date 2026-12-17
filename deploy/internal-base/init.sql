\getenv app_password APP_PASSWORD
\getenv lf_password LF_PASSWORD
CREATE ROLE deerflow LOGIN PASSWORD :'app_password';
CREATE ROLE langfuse LOGIN PASSWORD :'lf_password';
CREATE DATABASE deerflow OWNER deerflow;
CREATE DATABASE langfuse OWNER langfuse;
REVOKE CONNECT ON DATABASE deerflow FROM PUBLIC;
REVOKE CONNECT ON DATABASE langfuse FROM PUBLIC;
