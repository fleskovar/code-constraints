namespace Loops;

/// <summary>Every loop that a sequence diagram shows.</summary>
public class Worker
{
    public int Drain(Queue queue, Log log)
    {
        // <uml-sequence name="drain" root="this">
        log.Start();
        while (queue.HasNext())
        {
            var job = queue.Pop();
            if (job.Urgent)
            {
                job.Run();
            }
            foreach (var step in job.Steps())
            {
                step.Apply();
            }
        }
        do
        {
            log.Flush();
        } while (log.Dirty());
        for (int i = queue.First();
             i < queue.Last(); i = queue.After(i))
            queue.Touch(i);
        return log.Total();
        // </uml-sequence>
    }

    public void Blocks(Store store)
    {
        // <uml-sequence name="blocks" root="this">
        using (var held = store.Lock())
        {
            while (held.Busy()) held.Wait();
        }
        lock (store)
        {
            foreach (var x in store.All()) x.Save();
        }
        try
        {
            while (true) { store.Pump(); }
        }
        catch (StoreException e)
        {
            store.Reset();
        }
        finally
        {
            store.Close();
        }
        switch (store.State())
        {
            case 1:
                while (store.Busy()) { store.Wait(); }
                break;
            default:
                store.Reopen();
                break;
        }
        // </uml-sequence>
    }

    public void Forever(Bus bus)
    {
        bus.Connect();
        while (true)
        {
            // <uml-sequence name="one_pass" root="this">
            var message = bus.Receive();
            if (message.Ok())
            {
                bus.Ack(message);
            }
            // </uml-sequence>
        }
    }

    public void Walk(Bus bus)
    {
        // <uml-activity name="walk" granularity="control-flow">
        foreach (var m in bus.All())
        {
            m.Read();
        }
        do
        {
            bus.Poll();
        } while (bus.Waiting());
        // </uml-activity>
    }
}
