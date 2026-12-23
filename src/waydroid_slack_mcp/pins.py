"""Calibrated English Slack layout. Never infer pin state from the tab count."""
import time

from .android import Channel, chrome, control, exact, guarded_tap, label, one, require, walk


class PinChannel(Channel):
    def press_parent(self, u, row):
        # On a post after unpinning, the visible gutter opened a profile.
        if "pinned" not in self.req:
            return super().press_parent(u, row)
        self.press_card_menu(row, u, "messages_list")

    def target(self, req, p):
        require(p.get("slack_connect") is False and p.get("private") is True)
        require(req["ts"] == p["anchor_ts"] and p["anchor_author"] == p["author"])
        self.bind(req, p | {"start_session": False, "reconnect_serial": None})
        nodes = self.view()
        self.header(nodes)
        require(self.solo_channel(nodes))
        require(self.link(p["anchor"]) == req["ts"])
        self.receipt = dict(message_ts=req["ts"], permalink=self.observed_url)
        nodes = self.view()
        row = self.row(nodes, p["anchor"])
        marked = any(n.get("identifier") == "com.Slack:id/indicator_text"
                     and label(n) == "Pinned" for n in walk([row]))
        return nodes, row, marked

    def action(self, nodes, *, verify=False):
        exact(nodes, "Close sheet")
        exact(nodes, "More actions")
        item = one(n for n in nodes if label(n) in
                   ("Pin to conversation", "Unpin from conversation"))
        require(self.visible(item))
        require(label(item) == ("Pin to conversation" if self.req["pinned"] != verify
                                else "Unpin from conversation"))
        return item

    def prepare(self, req, p, files):
        nodes, row, marked = self.target(req, p)
        require(not files and marked != req["pinned"])
        self.open_actions(nodes, row)
        self.action(self.view())
        return True

    def open_actions(self, nodes, row):
        self.press_parent(nodes, row)
        menu = self.message_menu(True)
        self.tap(exact(menu, "More actions"))
        menu = self.view()
        exact(menu, "Close sheet")
        exact(menu, "More actions")
        if not any(self.visible(n) and label(n) in ("Pin to conversation", "Unpin from conversation")
                   for n in menu):
            width, height = self.size
            self.unlocked()
            self.adb("shell", f"input swipe {width//2} {height*84//100} {width//2} {height*32//100} 520")
            time.sleep(0.8)

    def submit(self):
        item = self.action(self.view())
        require(self.deadline is None or time.time() < self.deadline)
        guarded_tap(self, item, self.deadline, first=True)

    def verify(self):
        time.sleep(0.8)
        return self.reconcile(self.req, self.p)

    def reconcile(self, req, p):
        nodes, row, marked = self.target(req, p)
        if marked != req["pinned"]:
            return False
        # A stale Pinned badge alone cannot confirm a successful change.
        self.open_actions(nodes, row)
        try:
            self.action(self.view(), verify=True)
        finally:
            self.back()
        return True

    def channel_title(self, nodes):
        return one(n for n in nodes if chrome(n) == "#" + self.title() and self.visible(n))

    def select_tab(self, title, name):
        self.tap(title)
        details = self.view()
        self.channel_title(details)
        exact(details, "1 member")
        exact(details, "Members")
        tab = exact(details, name)
        require(self.visible(tab))
        self.tap(tab)
        return self.view()

    def pins(self, nodes):
        page = self.select_tab(self.toolbar(nodes), "Pins")
        title = self.channel_title(page)
        exact(page, "Pins")
        try:
            if any(n.get("identifier") == "com.Slack:id/emptyStateSubtitle"
                   and label(n) == "Long-press on a message to pin it to the channel."
                   and self.visible(n) for n in page):
                return [], True
            box = control(page, "item_list")
            require(self.visible(box))
            rows = [label(n) for n in walk([box])
                    if n.get("identifier") == "com.Slack:id/message_content"
                    and self.visible(n)]
            require(rows)
            return rows, False
        finally:
            current = self.select_tab(title, "Messages")
            self.header(current)
            jumps = self.latest_controls(current)
            if jumps and not self.latest_controls(nodes):
                self.tap(one(jumps))
                self.header(self.view())
