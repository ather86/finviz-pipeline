import aiohttp
import json
import uuid
import os
import asyncio
import random
import time
import logging
from typing import Optional


class ComfyStyler:
    """
    Interacts with a ComfyUI server to stylize diagrams using a ControlNet workflow.
    """
    def __init__(self, server_address="127.0.0.1:8188",
                 workflow_path="src/workflow_api.json",
                 timeout=300):
        self.server_address = server_address
        self.client_id = str(uuid.uuid4())
        self.workflow_path = workflow_path
        self.timeout = timeout
        self.logger = logging.getLogger(__name__)

        # Mapping of logical names to Node IDs in the JSON.
        # Update these if you change your workflow_api.json!
        self.node_map = {
            "positive_prompt": "6",
            "negative_prompt": "7",
            "image_loader": "10",
            "sampler": "3",
            "save_image": "9"
        }

    def _load_workflow(self) -> dict:
        """Loads the ComfyUI API workflow from a JSON file."""
        try:
            with open(self.workflow_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            raise FileNotFoundError(
                f"Workflow file missing: {self.workflow_path}. "
                "Go to ComfyUI > Settings > Enable Dev Mode > Save (API Format) "
                "and save the file to the src directory."
            )
        except json.JSONDecodeError:
            raise ValueError(f"Invalid JSON in workflow file: {self.workflow_path}")

    async def _queue_prompt(self, prompt_workflow: dict):
        """Sends a workflow to the ComfyUI server to be queued."""
        payload = {"prompt": prompt_workflow, "client_id": self.client_id}
        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(
                    f"http://{self.server_address}/prompt", json=payload
                ) as response:
                    response.raise_for_status()
                    return await response.json()
            except aiohttp.ClientConnectorError as e:
                raise ConnectionError(
                    f"Cannot connect to ComfyUI server at {self.server_address}. "
                    "Is it running?"
                ) from e

    async def _upload_image(self, filepath: str) -> str:
        """Uploads an image to the ComfyUI server's input directory."""
        async with aiohttp.ClientSession() as session:
            with open(filepath, 'rb') as f:
                data = aiohttp.FormData()
                data.add_field('image', f,
                               filename=os.path.basename(filepath),
                               content_type='image/png')
                data.add_field('overwrite', 'true')
                try:
                    async with session.post(
                        f"http://{self.server_address}/upload/image", data=data
                    ) as response:
                        response.raise_for_status()
                        upload_data = await response.json()
                        return upload_data['name']
                except aiohttp.ClientConnectorError as e:
                    raise ConnectionError(
                        f"Cannot connect to ComfyUI server at "
                        f"{self.server_address} to upload image."
                    ) from e

    async def _get_history(self, prompt_id: str) -> Optional[str]:
        """
        Polls the ComfyUI history API to get the output image filename.

        Returns:
            The filename of the generated image, or None if timed out.
        """
        start_time = time.time()
        consecutive_failures = 0
        max_retries = 3

        while time.time() - start_time < self.timeout:
            async with aiohttp.ClientSession() as session:
                try:
                    async with session.get(
                        f"http://{self.server_address}/history"
                        f"?prompt_id={prompt_id}"
                    ) as response:
                        response.raise_for_status()
                        history = await response.json()

                        if prompt_id in history:
                            outputs = history[prompt_id].get('outputs', {})
                            save_node_id = self.node_map["save_image"]
                            if (save_node_id in outputs
                                    and 'images' in outputs[save_node_id]):
                                image_info = outputs[save_node_id]['images'][0]
                                return image_info['filename']

                        consecutive_failures = 0
                        await asyncio.sleep(1)

                except aiohttp.ClientConnectorError:
                    consecutive_failures += 1
                    self.logger.warning(
                        "Connection to ComfyUI lost during polling "
                        f"(attempt {consecutive_failures}/{max_retries})."
                    )
                    if consecutive_failures >= max_retries:
                        self.logger.error(
                            "Max retries reached polling ComfyUI history."
                        )
                        return None
                    await asyncio.sleep(2)

                except Exception as e:
                    self.logger.error(f"Error polling ComfyUI history: {e}")
                    await asyncio.sleep(1)

        self.logger.error(
            f"ComfyUI generation timed out after {self.timeout}s."
        )
        return None

    async def generate_fintech_visual(self, positive_intent: str,
                                       diagram_path: str) -> Optional[str]:
        """
        Queues a ComfyUI workflow to stylize a banking diagram
        using ControlNet Canny.

        Returns:
            URL of the generated image on ComfyUI server, or None on failure.
        """
        self.logger.info("Uploading diagram for stylization...")
        diagram_filename = await self._upload_image(diagram_path)
        self.logger.info(f"Diagram '{diagram_filename}' uploaded to ComfyUI.")

        prompt_workflow = self._load_workflow()

        positive_prompt = (
            f"Cinematic fintech interface, holographic banking data, "
            f"{positive_intent}, deep blues and gold highlights, "
            f"8k, Unreal Engine 5 render, masterpiece, high detail"
        )
        negative_prompt = (
            "blurry, low quality, messy text, distorted lines, "
            "watermark, signature, ugly, amateur"
        )

        prompt_workflow[self.node_map["positive_prompt"]]["inputs"]["text"] = (
            positive_prompt
        )
        prompt_workflow[self.node_map["negative_prompt"]]["inputs"]["text"] = (
            negative_prompt
        )
        prompt_workflow[self.node_map["image_loader"]]["inputs"]["image"] = (
            diagram_filename
        )
        prompt_workflow[self.node_map["sampler"]]["inputs"]["seed"] = (
            random.randint(0, 2**32 - 1)
        )

        self.logger.info("Sending workflow to ComfyUI GPU...")
        queue_response = await self._queue_prompt(prompt_workflow)
        prompt_id = queue_response.get('prompt_id')

        if not prompt_id:
            self.logger.error("Failed to queue prompt on ComfyUI.")
            return None

        self.logger.info(f"Queued on GPU. Prompt ID: {prompt_id}")
        self.logger.info("Waiting for image generation to complete...")
        output_image_filename = await self._get_history(prompt_id)

        if output_image_filename:
            image_url = (
                f"http://{self.server_address}/view"
                f"?filename={output_image_filename}&type=output"
            )
            self.logger.info(f"Image generated: {image_url}")
            return image_url

        self.logger.error("Image generation timed out or failed.")
        return None
