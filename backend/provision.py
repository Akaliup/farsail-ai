"""Create the first production administrator before starting the API."""

import argparse
from getpass import getpass

from pydantic import ValidationError

from . import runtime, security, storage, store


def provision(username, password):
    runtime.validate()
    if not runtime.production():
        raise RuntimeError("请先设置 SAIL_ENV=production")
    try:
        account = security.Login(username=username, password=password)
    except ValidationError:
        raise ValueError("账号需 2 至 40 个有效字符，密码需 10 至 128 个字符") from None
    with storage.production_lock():
        storage.prepare_pg()
        store.init()
        return create_first_admin(account)


def create_first_admin(account):
    with store.db(True) as c:
        security.init(c)
        if c.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            if not security.has_admin(c):
                raise RuntimeError(
                    "已有账号但缺少有效管理员，请联系数据库管理员恢复账号"
                )
            return False
        c.execute(
            "INSERT INTO accounts(username,hashed,role,sites,created) VALUES(?,?,'admin',?,?)",
            (
                account.username,
                security.ph.hash(account.password),
                store.dump(store.SITES),
                store.now(),
            ),
        )
        store.audit(c, "*", "离线初始化主管", account.username)
        return True


def main():
    parser = argparse.ArgumentParser(description="首次部署时初始化生产管理员")
    parser.add_argument("username")
    args = parser.parse_args()
    runtime.validate()
    password = getpass("管理员密码（10 至 128 个字符） ")
    if password != getpass("再次输入密码 "):
        parser.error("两次输入不一致")
    try:
        created = provision(args.username, password)
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print("已创建管理员" if created else "已有账号，未修改任何账号")


if __name__ == "__main__":
    main()
