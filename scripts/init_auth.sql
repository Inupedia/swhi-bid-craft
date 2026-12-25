-- 认证数据与各账号业务表分开存放。
CREATE SCHEMA IF NOT EXISTS bidcraft_auth;
CREATE TABLE IF NOT EXISTS bidcraft_auth.users (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  username VARCHAR(40) UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin','editor','viewer')),
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  can_ai BOOLEAN NOT NULL DEFAULT FALSE,
  can_export BOOLEAN NOT NULL DEFAULT TRUE,
  workspace TEXT NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE bidcraft_auth.users IS '账号与权限';
COMMENT ON COLUMN bidcraft_auth.users.id IS '用户编号';
COMMENT ON COLUMN bidcraft_auth.users.username IS '登录名';
COMMENT ON COLUMN bidcraft_auth.users.password_hash IS '密码哈希';
COMMENT ON COLUMN bidcraft_auth.users.role IS '角色';
COMMENT ON COLUMN bidcraft_auth.users.enabled IS '是否启用';
COMMENT ON COLUMN bidcraft_auth.users.can_ai IS '允许付费模型及解析';
COMMENT ON COLUMN bidcraft_auth.users.can_export IS '允许导出';
COMMENT ON COLUMN bidcraft_auth.users.workspace IS '用户独立业务模式名';
COMMENT ON COLUMN bidcraft_auth.users.created_at IS '注册时间';
CREATE TABLE IF NOT EXISTS bidcraft_auth.sessions (
  digest TEXT PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES bidcraft_auth.users ON DELETE CASCADE,
  expires_at TIMESTAMPTZ NOT NULL
);
COMMENT ON TABLE bidcraft_auth.sessions IS '登录会话';
COMMENT ON COLUMN bidcraft_auth.sessions.digest IS '会话令牌摘要';
COMMENT ON COLUMN bidcraft_auth.sessions.user_id IS '用户编号';
COMMENT ON COLUMN bidcraft_auth.sessions.expires_at IS '过期时间';
CREATE INDEX IF NOT EXISTS sessions_user ON bidcraft_auth.sessions(user_id);

-- 首页2技能中心，管理员统一发布；业务内容留在账号工作区。
CREATE TABLE IF NOT EXISTS bidcraft_auth.skills (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 published INTEGER,
 latest INTEGER NOT NULL DEFAULT 0
);
COMMENT ON TABLE bidcraft_auth.skills IS '首页2全局技能发布指针';
COMMENT ON COLUMN bidcraft_auth.skills.id IS '技能标识';
COMMENT ON COLUMN bidcraft_auth.skills.published IS '启用版本，空值表示停用';
COMMENT ON COLUMN bidcraft_auth.skills.latest IS '最新编辑版本';
CREATE TABLE IF NOT EXISTS bidcraft_auth.skill_versions (
 skill UUID REFERENCES bidcraft_auth.skills ON DELETE CASCADE,
 number INTEGER NOT NULL,
 spec JSONB NOT NULL,
 author BIGINT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(skill,number)
);
COMMENT ON TABLE bidcraft_auth.skill_versions IS '技能不可变版本';
COMMENT ON COLUMN bidcraft_auth.skill_versions.skill IS '所属技能';
COMMENT ON COLUMN bidcraft_auth.skill_versions.number IS '修订号';
COMMENT ON COLUMN bidcraft_auth.skill_versions.spec IS '指令、参考资料和适用范围';
COMMENT ON COLUMN bidcraft_auth.skill_versions.author IS '编辑账号';
COMMENT ON COLUMN bidcraft_auth.skill_versions.created_at IS '保存时间';
CREATE TABLE IF NOT EXISTS bidcraft_auth.skill_runs (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 scope TEXT NOT NULL,
 lot UUID NOT NULL,
 stage TEXT NOT NULL,
 action TEXT NOT NULL,
 matches JSONB NOT NULL,
 status TEXT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE bidcraft_auth.skill_runs IS '技能执行记录，不记录文档、提示词和模型输出';
COMMENT ON COLUMN bidcraft_auth.skill_runs.id IS '调用标识';
COMMENT ON COLUMN bidcraft_auth.skill_runs.scope IS '账号工作区';
COMMENT ON COLUMN bidcraft_auth.skill_runs.lot IS '标段编号';
COMMENT ON COLUMN bidcraft_auth.skill_runs.stage IS '执行阶段';
COMMENT ON COLUMN bidcraft_auth.skill_runs.action IS '阶段动作';
COMMENT ON COLUMN bidcraft_auth.skill_runs.matches IS '应用的技能版本及裁剪情况';
COMMENT ON COLUMN bidcraft_auth.skill_runs.status IS '执行状态';
COMMENT ON COLUMN bidcraft_auth.skill_runs.created_at IS '调用时间';
CREATE INDEX IF NOT EXISTS skill_runs_scope_time ON bidcraft_auth.skill_runs(scope,created_at DESC);
