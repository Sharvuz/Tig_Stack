"""One read-only sample for the TIG ESXi Host dashboard."""
import os
import ssl
from urllib.request import Request, urlopen


def tag(value):
    if any(c in value for c in "\r\n"):
        raise ValueError("Invalid tag")
    return value.replace("\\", "\\\\").replace(" ", "\\ ").replace(",", "\\,").replace("=", "\\=")


def sample(host, address):
    summary = host.summary
    hw, usage = summary.hardware, summary.quickStats
    cpu_capacity = hw.cpuMhz * hw.numCpuCores
    cpu = usage.overallCpuUsage * 100 / cpu_capacity if usage.overallCpuUsage is not None else None
    ram = usage.overallMemoryUsage * 1024**2 * 100 / hw.memorySize if usage.overallMemoryUsage is not None else None
    labels = "esxi=" + tag(address)
    values = {"cpu_percent": cpu, "ram_percent": ram}
    fields = [f"{key}={value:.4f}" for key, value in values.items() if value is not None]
    if fields:
        yield f"esxi_host,{labels} " + ",".join(fields)
    for datastore in host.datastore:
        data = datastore.summary
        if not data.accessible or not data.capacity:
            continue
        percent = (data.capacity - data.freeSpace) * 100 / data.capacity
        yield (f"esxi_datastore,{labels},datastore={tag(data.name)} "
               f"used_percent={percent:.4f},free_bytes={data.freeSpace}i,capacity_bytes={data.capacity}i")


def collect():
    from pyVim.connect import SmartConnect, Disconnect
    from pyVmomi import vim
    address = os.environ["ESXI_HOST"]
    pin = os.environ["ESXI_THUMBPRINT"]
    if len(pin) != 64: raise ValueError("Invalid certificate fingerprint")
    context = ssl._create_unverified_context()
    service = SmartConnect(host=address, port=int(os.getenv("ESXI_PORT", "443")),
                           user=os.environ["ESXI_USER"], pwd=os.environ["ESXI_PASS"],
                           sslContext=context, thumbprint=pin, httpConnectionTimeout=10)
    try:
        content = service.RetrieveContent()
        if content.about.apiType != "HostAgent":
            raise RuntimeError("Standalone ESXi required")
        for dc in content.rootFolder.childEntity:
            if isinstance(dc, vim.Datacenter):
                for compute in dc.hostFolder.childEntity:
                    if isinstance(compute, vim.ComputeResource):
                        for host in compute.host:
                            return list(sample(host, address))
        raise RuntimeError("No visible ESXi host")
    finally:
        Disconnect(service)


def write_sample():
    lines = collect()
    payload = ("\n".join(lines) + "\n").encode()
    request = Request("http://influxdb:8086/write?db=telegraf", data=payload,
                      headers={"Content-Type":"text/plain"})
    with urlopen(request, timeout=8) as response:
        if response.status != 204:
            raise RuntimeError("InfluxDB write failed")
    print("ESXi samples written:", len(lines))


if __name__ == "__main__":
    import time
    from pyVmomi import vim
    while True:
        try:
            write_sample()
        except vim.fault.InvalidLogin:
            print("Check ESXi read-only credentials")
            time.sleep(900)
            continue
        except Exception as error:
            print("ESXi polling failed:", type(error).__name__)
        time.sleep(30)
