
import urllib3
import csv
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from catalystwan.session import create_manager_session
from datetime import datetime
import json
from pygments import highlight, lexers, formatters

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def tprint(message):
    """Print with timestamp prefix in format [HH:MM:SS DDMMYYYY]"""
    timestamp = datetime.now().strftime("[%H:%M:%S %d%m%Y]")
    print(f"{timestamp} {message}")


def pretty_print_dict_as_json(data):
    """Print dictionary as colored JSON format."""

    formatted_json = json.dumps(data, indent=4)
    colorful_json = highlight(
        formatted_json, lexers.JsonLexer(), formatters.TerminalFormatter()
    )
     
    print(colorful_json)


def get_vmanage_credentials():

    parser = ArgumentParser(description="Obtain vManage credentials from CLI arguments")
    parser.add_argument("--VMANAGE_IP", required=True, help="VMANAGE IP or Hostname")
    parser.add_argument("--VMANAGE_USER", required=True, help="VMANAGE Username")
    parser.add_argument("--VMANAGE_PASSWORD", required=True, help="VMANAGE Password")
    parser.add_argument("--VMANAGE_PORT", default="443", help="VMANAGE Port", type=int)
    parser.add_argument(
        "--MAX_WORKERS",
        default=20,
        help="Maximum number of worker threads for tunnel collection (max: 80)",
        type=int,
    )
    args = parser.parse_args()

    if args.MAX_WORKERS > 80:
        parser.error("--MAX_WORKERS cannot be greater than 80")
    if args.MAX_WORKERS < 1:
        parser.error("--MAX_WORKERS must be at least 1")

    return (
        args.VMANAGE_IP,
        args.VMANAGE_USER,
        args.VMANAGE_PASSWORD,
        args.VMANAGE_PORT,
        args.MAX_WORKERS,
    )


def parse_data_from_get_request(session, endpoint):

    tprint("Fetching data from {}".format(endpoint))

    response = session.get(endpoint)
    data = response.json()["data"]

    return data


def collect_tunnel_stats_for_device(session, systemIP):

    endpoint = "/dataservice/statistics/approute/tunnels/health/latency?limit=100000&deviceIP={}".format(systemIP)
    
    try:
        response = session.get(endpoint)
        data = response.json()["data"]
    
    except Exception as error:
        tprint(f"Failed to collect tunnel stats for {systemIP}: {error}")
        data = []

    return data


def save_data_to_csv(destination_file, data):

    if not data:
        tprint(f"No data to save for {destination_file}")
        return

    headers = data[0].keys()
    data_table = [list(item.values()) for item in data]

    with open(destination_file, "w") as f:
        csv_writer = csv.writer(f)
        csv_writer.writerow(headers)
        csv_writer.writerows(data_table)

    tprint(f"{destination_file} saved!")


if __name__ == "__main__":

    url, username, password, port, max_workers_arg = get_vmanage_credentials()

    device_endpoint = "/dataservice/device"

    with create_manager_session(
        url=url,
        username=username,
        password=password,
        port=int(port),
    ) as session:

        if session:
            tprint("vManage Session created successfully!")

        device_list = parse_data_from_get_request(session, device_endpoint)
        tprint("Removing SDWAN Controllers from device list")
        edge_list = [
            device for device in device_list if device.get("device-type") == "vedge" 
        ]
        tprint("Edges found: {}".format(len(edge_list)))
        save_data_to_csv("devices.csv", edge_list)

        all_tunnels_stats = []        
        max_workers = min(max_workers_arg, max(1, len(edge_list)))
        tprint("Collecting tunnel stats for all devices in blocks of {}".format(max_workers))

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_system_ip = {
                executor.submit(
                    collect_tunnel_stats_for_device,
                    session,
                    device.get("system-ip"),
                ): device.get("system-ip")
                for device in edge_list
                if device.get("system-ip")
            }

            for future in as_completed(future_to_system_ip):
                system_ip = future_to_system_ip[future]
                try:
                    tunnels_stats = future.result()
                    all_tunnels_stats.extend(tunnels_stats)
                except Exception as error:
                    tprint(f"Error while processing {system_ip}: {error}")

        tprint(f"Collected tunnel stats for {len(all_tunnels_stats)} tunnels across {len(edge_list)} devices.")

        save_data_to_csv("tunnels_stats.csv", all_tunnels_stats)

        tprint("Done!")

    tprint("vManage Session closed!")
