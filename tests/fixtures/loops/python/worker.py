"""Every loop that a sequence diagram shows, nested in the ways that matter."""


class Worker:
    def drain(self, queue, log) -> int:
        # <uml-sequence name="drain" root="self">
        log.start()
        while queue.has_next():
            job = queue.pop()
            if job.urgent:
                job.run()
            for step in job.steps():
                step.apply()
        else:
            log.empty()
        return log.total()
        # </uml-sequence>

    async def blocks(self, store, stream) -> None:
        # <uml-sequence name="blocks" root="self">
        with store.lock() as held:
            async for item in stream.read():
                held.put(item)
        try:
            while True:
                store.flush()
        except store.errors():
            store.reset()
        else:
            store.commit()
        finally:
            store.close()
        match store.state():
            case "open":
                while store.busy():
                    store.wait()
            case _:
                store.reopen()
        # </uml-sequence>

    def forever(self, bus) -> None:
        bus.connect()
        while True:
            # <uml-sequence name="one_pass" root="self">
            message = bus.receive()
            if message.ok():
                bus.ack(message)
            # </uml-sequence>

    def arms(self, bus) -> None:
        if bus.ready():
            bus.skip()
        elif bus.waiting():
            # <uml-activity name="second_arm" granularity="control-flow">
            while bus.waiting():
                bus.poll()
            # </uml-activity>
        else:
            try:
                bus.stop()
            finally:
                # <uml-sequence name="deep" root="self">
                bus.close()
                # </uml-sequence>

    def pure(self, n: int) -> int:
        # <uml-sequence name="no_calls" root="self">
        while n > 10:
            n -= 1
        self.report(n)
        # </uml-sequence>
        return n
