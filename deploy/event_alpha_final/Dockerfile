FROM public.ecr.aws/lambda/python:3.12

COPY deploy/event_alpha_final/requirements.txt ${LAMBDA_TASK_ROOT}/requirements.txt
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt

COPY src ${LAMBDA_TASK_ROOT}/src
COPY event_v6 ${LAMBDA_TASK_ROOT}/event_v6
COPY scripts ${LAMBDA_TASK_ROOT}/scripts
COPY config/event_alpha_final ${LAMBDA_TASK_ROOT}/config/event_alpha_final
COPY deploy/event_alpha_final/__init__.py ${LAMBDA_TASK_ROOT}/deploy/event_alpha_final/__init__.py
COPY deploy/event_alpha_final/persist.py ${LAMBDA_TASK_ROOT}/deploy/event_alpha_final/persist.py
COPY deploy/event_alpha_final/handler.py ${LAMBDA_TASK_ROOT}/deploy/event_alpha_final/handler.py

CMD ["deploy.event_alpha_final.handler.handler"]
